"""Tests for db.py (temp sqlite file, injected timestamps)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from db import DB, DAY, quality_from  # noqa: E402

T0 = 1_800_000_000.0  # fixed "now"


class DBTestCase(unittest.TestCase):
    def setUp(self):
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.db = DB(self.path)

    def tearDown(self):
        self.db.close()
        os.remove(self.path)

    def log(self, sid, turn, acc, hint=False, hes=1.0, wpm=100.0, ts=T0,
            script="las-vacaciones"):
        self.db.log_line(sid, script, turn, "target", "heard", acc, hint, hes,
                         wpm, ["a"], [("b", "c")], ["d"], ts=ts)


class TestQuality(unittest.TestCase):
    def test_mapping(self):
        self.assertEqual(quality_from(1.0, False), 5)
        self.assertEqual(quality_from(1.0, True), 3)
        self.assertEqual(quality_from(0.85, False), 3)
        self.assertEqual(quality_from(0.8, True), 3)
        self.assertEqual(quality_from(0.6, False), 2)
        self.assertEqual(quality_from(0.5, False), 2)
        self.assertEqual(quality_from(0.49, False), 1)
        self.assertEqual(quality_from(0.0, True), 1)


class TestLogging(DBTestCase):
    def test_log_and_summary(self):
        sid = self.db.start_session("las-vacaciones", "A", 1, now=T0)
        self.log(sid, 1, 1.0, hint=False, hes=0.5, wpm=120, ts=T0 + 1)
        self.log(sid, 3, 0.5, hint=True, hes=1.5, wpm=80, ts=T0 + 2)
        s = self.db.session_summary(sid)
        self.assertEqual(s["lines"], 2)
        self.assertAlmostEqual(s["avg_accuracy"], 0.75)
        self.assertEqual(s["hints"], 1)
        self.assertAlmostEqual(s["avg_hesitation"], 1.0)
        self.assertAlmostEqual(s["avg_wpm"], 100.0)
        self.assertEqual(s["perfect"], 1)
        self.assertEqual(s["role"], "A")
        self.assertEqual([r["turn_n"] for r in s["rows"]], [1, 3])
        row = s["rows"][1]
        self.assertTrue(row["hint_used"])
        self.assertEqual(row["missing"], ["a"])
        self.assertEqual(row["substituted"], [["b", "c"]])
        self.assertEqual(row["extra"], ["d"])
        self.assertEqual(row["mode"], "play")

    def test_empty_session(self):
        sid = self.db.start_session("de-compras", "B", 2, now=T0)
        s = self.db.session_summary(sid)
        self.assertEqual(s["lines"], 0)
        self.assertEqual(s["avg_accuracy"], 0.0)

    def test_unicode_round_trip(self):
        sid = self.db.start_session("de-compras", "A", 1, now=T0)
        self.db.log_line(sid, "de-compras", 2, "¡Qué ganga!", "que ganga", 1.0,
                         False, 0.2, 90, ["qué"], [], [], ts=T0)
        r = self.db.session_summary(sid)["rows"][0]
        self.assertEqual(r["target"], "¡Qué ganga!")
        self.assertEqual(r["missing"], ["qué"])

    def test_stats(self):
        sid = self.db.start_session("las-vacaciones", "A", 1, now=T0)
        self.log(sid, 1, 0.4, ts=T0)
        self.log(sid, 1, 1.0, ts=T0 + 1)
        st = self.db.stats("las-vacaciones")
        self.assertEqual(len(st), 1)
        self.assertEqual(st[0]["attempts"], 2)
        self.assertAlmostEqual(st[0]["avg_accuracy"], 0.7)
        self.assertEqual(st[0]["best_accuracy"], 1.0)
        self.assertEqual(st[0]["last_accuracy"], 1.0)
        self.assertEqual(self.db.stats("de-compras"), [])


class TestSM2(DBTestCase):
    def test_intervals_grow_on_quality_5(self):
        intervals, now = [], T0
        for _ in range(5):
            self.db.update_review("las-vacaciones", 1, 5, now=now)
            st = self.db.review_state("las-vacaciones", 1)
            intervals.append(st["interval"])
            self.assertAlmostEqual(st["due"], now + st["interval"] * DAY)
            now = st["due"]
        self.assertEqual(intervals[:2], [1.0, 6.0])
        for a, b in zip(intervals, intervals[1:]):
            self.assertGreater(b, a)
        self.assertGreater(self.db.review_state("las-vacaciones", 1)["ease"], 2.5)

    def test_reset_on_low_quality(self):
        for i in range(3):
            self.db.update_review("las-vacaciones", 1, 5, now=T0 + i)
        st = self.db.review_state("las-vacaciones", 1)
        self.assertEqual(st["repetitions"], 3)
        ease_before = st["ease"]
        self.db.update_review("las-vacaciones", 1, 2, now=T0 + 10)
        st = self.db.review_state("las-vacaciones", 1)
        self.assertEqual(st["repetitions"], 0)
        self.assertEqual(st["interval"], 1.0)
        self.assertLess(st["ease"], ease_before)
        self.assertAlmostEqual(st["due"], T0 + 10 + DAY)

    def test_ease_floor(self):
        for i in range(20):
            self.db.update_review("x", 1, 0, now=T0 + i)
        self.assertAlmostEqual(self.db.review_state("x", 1)["ease"], 1.3)


class TestWeakLines(DBTestCase):
    def test_order_and_exclusions(self):
        sid = self.db.start_session("las-vacaciones", "A", 1, now=T0)
        # line 1: perfect, reviewed -> not due for a day -> excluded
        self.log(sid, 1, 1.0)
        self.db.update_review("las-vacaciones", 1, 5, now=T0)
        # line 3: weak (0.3), due now
        self.log(sid, 3, 0.3)
        self.db.update_review("las-vacaciones", 3, 1, now=T0 - 2 * DAY)
        # line 5: medium (0.6), due now
        self.log(sid, 5, 0.6)
        self.db.update_review("las-vacaciones", 5, 2, now=T0 - 2 * DAY)
        # line 7: very weak (0.1) but NOT due yet; never perfect -> included after due ones
        self.log(sid, 7, 0.1)
        self.db.update_review("las-vacaciones", 7, 3, now=T0)
        # line 9: attempted, no review row -> treated as due now
        self.log(sid, 9, 0.9)
        # line 11 never attempted: only a review row, must be excluded
        self.db.update_review("las-vacaciones", 11, 1, now=T0 - 5 * DAY)

        weak = self.db.weak_lines(now=T0)
        self.assertEqual([w["turn_n"] for w in weak], [3, 5, 9, 7])
        self.assertTrue(all(w["attempts"] >= 1 for w in weak))
        self.assertFalse(weak[-1]["due_now"])
        self.assertEqual(len(self.db.weak_lines(limit=2, now=T0)), 2)

        # a day later, line 1 is due again and joins the due group
        later = self.db.weak_lines(now=T0 + 2 * DAY)
        self.assertIn(1, [w["turn_n"] for w in later])

    def test_lapse_after_perfect_stays_weak(self):
        sid = self.db.start_session("las-vacaciones", "A", 1, now=T0)
        self.log(sid, 3, 1.0, ts=T0)
        self.db.update_review("las-vacaciones", 3, 5, now=T0)
        t2 = T0 + DAY
        self.log(sid, 3, 0.2, ts=t2)
        self.db.update_review("las-vacaciones", 3, quality_from(0.2, False), now=t2)
        self.assertIn(3, [w["turn_n"] for w in self.db.weak_lines(now=t2 + 60)])

    def test_fixed_on_retry_stays_weak(self):
        sid = self.db.start_session("las-vacaciones", "A", 1, now=T0)
        self.log(sid, 5, 0.9, ts=T0)
        self.log(sid, 5, 1.0, ts=T0 + 1)          # retry fixed it
        self.db.update_review("las-vacaciones", 5, quality_from(0.9, False), now=T0)
        self.assertIn(5, [w["turn_n"] for w in self.db.weak_lines(now=T0 + 60)])

    def test_repeated_small_slips_stay_weak(self):
        sid = self.db.start_session("las-vacaciones", "A", 1, now=T0)
        self.log(sid, 7, 1.0, ts=T0)
        self.db.update_review("las-vacaciones", 7, 5, now=T0)
        now = T0
        for _ in range(3):
            now = self.db.review_state("las-vacaciones", 7)["due"]
            self.log(sid, 7, 0.85, ts=now)
            self.db.update_review("las-vacaciones", 7, quality_from(0.85, False), now=now)
            self.assertIn(7, [w["turn_n"] for w in self.db.weak_lines(now=now + 3600)])

    def test_clean_first_try_leaves_weak(self):
        sid = self.db.start_session("las-vacaciones", "A", 1, now=T0)
        self.log(sid, 9, 0.5, ts=T0)
        self.db.update_review("las-vacaciones", 9, 2, now=T0)
        self.log(sid, 9, 1.0, ts=T0 + DAY)
        self.db.update_review("las-vacaciones", 9, 5, now=T0 + DAY)
        self.assertNotIn(9, [w["turn_n"] for w in self.db.weak_lines(now=T0 + DAY + 60)])

    def test_script_filter_and_recent_avg(self):
        sid = self.db.start_session("de-compras", "A", 1, now=T0)
        self.log(sid, 2, 0.2, ts=T0, script="de-compras")
        self.log(sid, 2, 0.4, ts=T0 + 1, script="de-compras")
        self.log(sid, 4, 0.9, ts=T0, script="las-vacaciones")
        weak = self.db.weak_lines(script="de-compras", now=T0 + 5)
        self.assertEqual(len(weak), 1)
        self.assertEqual(weak[0]["turn_n"], 2)
        self.assertAlmostEqual(weak[0]["avg_accuracy"], 0.3)
        self.assertEqual(weak[0]["attempts"], 2)


if __name__ == "__main__":
    unittest.main()
