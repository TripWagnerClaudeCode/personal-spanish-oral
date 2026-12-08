"""Conversation engine on a simulated mic (Kokoro speech in place of you).

Script used: las-vacaciones, you = A (Trip). Turns 1-5:
  A1 ¡Hola, Owen! ¿Qué tal?            B2 ¡Hola, Trip! Muy bien, ¿y tú?
  A3 Regular, tengo mucho sueño. ¡Necesito ir de vacaciones!
  B4 Yo también. Mañana voy a hacer un viaje a Francia.
  A5 ¡Qué bien! ¿Fuiste a Francia el año pasado?
"""
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import audio  # noqa: E402
import conversation  # noqa: E402
from conversation import Bus, Config, Engine, Item  # noqa: E402

# "You" are faked with a Kokoro voice, so these need the voice files
needs_models = unittest.skipIf(
    audio.missing_models(),
    f"Kokoro voice models not found in {audio.MODELS} (run setup first)")

A1 = "¡Hola, Owen! ¿Qué tal?"
A3 = "Regular, tengo mucho sueño. ¡Necesito ir de vacaciones!"
A3_BAD = "Regular, tengo sueño. ¡Necesito ir de vacaciones!"      # "mucho" left out
A5 = "¡Qué bien! ¿Fuiste a Francia el año pasado?"


def say(text):
    return [["silence", 0.5], ["text", text], ["silence", 2.0]]


def cmd(name):
    return {"cmd": name}


TMP = tempfile.mkdtemp()


def run(listens, commands=(), db="t.db", **cfg):
    base = dict(script="vacaciones", role="A", level="cue", start=1, end=5,
                audio=False, db=os.path.join(TMP, db),
                sim={"listens": list(listens), "commands": list(commands)})
    base.update(cfg)
    bus = Bus()
    Engine(Config(**base), bus).run()
    ev = []
    while not bus.events.empty():
        ev.append(bus.events.get())
    return ev


def of(ev, kind):
    return [d for k, d in ev if k == kind]


def results(ev):
    """[(turn index, accuracy, skipped)] in the order lines were scored."""
    items = of(ev, "items")[0]["items"]
    out = []
    for d in of(ev, "row"):
        if "result" in d:
            out.append((items[d["i"]]["n"], round(d["result"]["accuracy"], 2), d["result"]["skipped"]))
    return out


def partner_said(ev):
    items = of(ev, "items")[0]["items"]
    return [items[d["row"]]["n"] for d in of(ev, "status")
            if d["state"] == "speaking" and d.get("who") not in (None, "line")]


@needs_models
class TestConversation(unittest.TestCase):
    def test_continuous_run_does_not_stop_on_mistakes(self):
        ev = run([say(A1), say(A3_BAD), say(A5)], db="cont.db")
        self.assertEqual(results(ev), [(1, 1.0, False), (3, 0.88, False), (5, 1.0, False)])
        self.assertEqual(partner_said(ev), [2, 4])
        self.assertFalse([d for d in of(ev, "status") if d["state"] in ("waiting", "paused")])
        s = of(ev, "summary")[0]
        self.assertEqual((s["totals"]["lines"], s["totals"]["first_perfect"]), (3, 2))
        missed = [r for r in s["rows"] if r["n"] == 3][0]["attempts"][0]["missing"]
        self.assertEqual(missed, ["mucho"])
        self.assertEqual(ev[-1][0], "finished")
        self.assertFalse(of(ev, "error"))

    def test_back_goes_to_previous_exchange(self):
        # at A5 press Back: Owen says B2 again, you redo A3, then B4, then A5
        ev = run([say(A1), say(A3_BAD), cmd("back"), say(A3), say(A5)], db="back.db")
        self.assertEqual(partner_said(ev), [2, 4, 2, 4])
        self.assertEqual([r[:2] for r in results(ev)], [(1, 1.0), (3, 0.88), (3, 1.0), (5, 1.0)])
        row3 = [r for r in of(ev, "summary")[0]["rows"] if r["n"] == 3][0]
        self.assertEqual((row3["tries"], row3["first"] < 1, row3["final"]), (2, True, 1.0))

    def test_retry_and_skip(self):
        ev = run([say(A1), cmd("retry"), say(A3), cmd("skip")], db="rs.db")
        self.assertEqual(results(ev), [(1, 1.0, False), (3, 1.0, False), (5, 0.0, True)])

    def test_otra_vez_by_voice_and_button(self):
        ev = run([say(A1), say("¡Otra vez!"), cmd("otra_vez"), say(A3), say(A5)], db="ov.db")
        self.assertEqual(partner_said(ev), [2, 2, 2, 4])
        self.assertEqual([r[0] for r in results(ev)], [1, 3, 5])   # "otra vez" is never scored

    def test_pause_then_resume(self):
        ev = run([say(A1), cmd("pause"), say(A3), say(A5)], db="pause.db")
        self.assertTrue([d for d in of(ev, "status") if d["state"] == "paused"])
        self.assertEqual([r[0] for r in results(ev)], [1, 3, 5])

    def test_stop_ends_with_summary(self):
        ev = run([say(A1), cmd("stop")], db="stop.db")
        self.assertEqual([r[0] for r in results(ev)], [1])
        self.assertEqual(of(ev, "summary")[0]["totals"]["lines"], 1)
        self.assertEqual(ev[-1][0], "finished")

    def test_restart_goes_to_top(self):
        ev = run([say(A1), cmd("restart"), say(A1), say(A3), say(A5)], db="rst.db")
        self.assertEqual(len(of(ev, "reset")), 1)
        self.assertEqual([r[0] for r in results(ev)], [1, 1, 3, 5])

    def test_stop_on_mistake_waits_for_choice(self):
        ev = run([say(A1), say(A3_BAD), say(A3), say(A5)], commands=["retry"],
                 stop_on_mistake=True, db="som.db")
        self.assertTrue([d for d in of(ev, "status") if d["state"] == "waiting"])
        self.assertEqual([r[:2] for r in results(ev)], [(1, 1.0), (3, 0.88), (3, 1.0), (5, 1.0)])

    def test_no_speech_pauses_and_skip_moves_on(self):
        ev = run([say(A1), [["silence", 1.0]], say(A5)], commands=["skip"], db="ns.db")
        paused = [d for d in of(ev, "status") if d["state"] == "paused"]
        self.assertTrue(paused and "didn't hear" in paused[0]["text"])
        self.assertEqual(results(ev), [(1, 1.0, False), (3, 0.0, True), (5, 1.0, False)])

    def test_hint_after_stall(self):
        ev = run([say(A1), [["silence", 5.0], ["text", A3], ["silence", 2.0]], say(A5)],
                 db="hint.db")
        hints = [d for d in of(ev, "row") if "hint" in d]
        self.assertTrue(hints)
        row3 = [r for r in of(ev, "summary")[0]["rows"] if r["n"] == 3][0]
        self.assertTrue(row3["hint"])

    def test_exam_partner_goes_off_script_feedback_at_end(self):
        ev = run([say(A1), say(A3), say(A5)], level="exam", deviate=1.0, seed=3, db="exam.db")
        items = of(ev, "items")[0]
        self.assertEqual(items["feedback"], "end")
        partner = [it for it in items["items"] if it["kind"] == "partner"]
        self.assertTrue(all(it["off_script"] for it in partner))
        self.assertEqual(of(ev, "summary")[0]["totals"]["off_script"], [2, 4])

    def test_drill_free_answer_then_back_to_script(self):
        ev = run([say("Estoy cansado, tengo sueño. Quiero ir de vacaciones."), say(A3),
                  say("Sí, fui a Francia."), say(A5)], mode="drill", start=2, end=4, db="drill.db")
        kinds = [it["kind"] for it in of(ev, "items")[0]["items"]]
        self.assertEqual(kinds.count("free"), 2)
        free = [d["free"] for d in of(ev, "row") if "free" in d]
        self.assertEqual(len(free), 2)
        self.assertEqual(sorted(free[0]["covered"]), ["ir de vacaciones", "sueño"])
        self.assertEqual([r[0] for r in results(ev)], [3, 5])

    def test_weak_and_lines_modes(self):
        run([say(A1), say(A3_BAD), say(A5)], db="weak.db")
        ev = run([say(A3)], mode="weak", db="weak.db")
        items = of(ev, "items")[0]["items"]
        self.assertEqual([(it["kind"], it["n"]) for it in items if it["kind"] != "label"],
                         [("partner", 2), ("me", 3)])
        ev = run([say(A5)], mode="lines", lines=[("las-vacaciones", 5)], db="weak.db")
        self.assertEqual(results(ev), [(5, 1.0, False)])

    def test_db_logs_every_attempt_and_grades_each_line_once(self):
        db = os.path.join(TMP, "back.db")
        con = sqlite3.connect(db)
        n3 = con.execute("select count(*) from attempts where turn_n=3").fetchone()[0]
        reviews = con.execute("select count(*) from review").fetchone()[0]
        self.assertEqual((n3, reviews), (2, 3))


class TestNames(unittest.TestCase):
    def test_partner_is_named_for_your_role(self):
        for role, partner in (("A", "Owen"), ("B", "Trip")):
            e = Engine(Config(role=role, start=1, end=4, sim={}), Bus())
            e.build_items()
            whos = {it.who for it in e.items if it.kind == "partner"}
            self.assertEqual(whos, {partner})


class TestErrors(unittest.TestCase):
    def test_user_errors_show_their_fix_not_a_traceback(self):
        self.assertEqual(conversation.error_text(audio.MicError(audio.BLOCKED_MSG)),
                         audio.BLOCKED_MSG)
        PortAudioError = type("PortAudioError", (Exception,), {})
        self.assertIn("Plug the headset in", conversation.error_text(PortAudioError("x")))
        try:
            raise KeyError("bug")
        except KeyError as e:
            self.assertIn("Traceback", conversation.error_text(e))
        dll = ImportError("DLL load failed while importing onnxruntime_pybind11_state: "
                          "The specified module could not be found.")
        self.assertIn("Visual C++ Redistributable",
                      conversation.error_text(dll).splitlines()[-1])

    def test_missing_voice_files_end_the_run_with_the_fix(self):
        tmp = tempfile.mkdtemp()
        import asr
        real = audio.TTS
        with mock.patch.object(audio, "TTS",
                               lambda: real(models_dir=Path(tmp), cache_dir=Path(tmp))), \
                mock.patch.object(asr.ASR, "_load", lambda self: None), \
                mock.patch.object(asr.ASR, "cached", lambda self: True):
            bus = Bus()
            Engine(Config(script="vacaciones", start=1, end=3, audio=True,
                          db=os.path.join(tmp, "m.db"), sim={"listens": []}), bus).run()
        ev = []
        while not bus.events.empty():
            ev.append(bus.events.get())
        errors = of(ev, "error")
        self.assertEqual(len(errors), 1)
        self.assertIn("voice files are missing", errors[0]["text"])
        self.assertNotIn("Traceback", errors[0]["text"])
        self.assertEqual(ev[-1][0], "finished")


class TestNavigation(unittest.TestCase):
    """handle(): where each control goes, on a hand-made item list."""

    def setUp(self):
        self.e = Engine(Config(sim={}), Bus())
        k = ["label", "partner", "me", "partner", "me", "partner", "me"]
        self.e.items = [Item(x, turn={"n": i, "text": "x"}) for i, x in enumerate(k)]

    def go(self, cmd, i):
        return self.e.handle(cmd, i)

    def test_controls(self):
        self.assertEqual(self.go("otra_vez", 4), 3)   # partner line before your line
        self.assertEqual(self.go("otra_vez", 3), 3)   # partner speaking: from the start
        self.assertEqual(self.go("retry", 4), 4)      # your line again
        self.assertEqual(self.go("retry", 5), 4)      # partner answering: your last line
        self.assertEqual(self.go("back", 4), 1)       # cue of your previous line
        self.assertEqual(self.go("back", 2), 1)       # first line: replay its cue
        self.assertEqual(self.go("continue", 3), 4)   # partner speaking: to your turn
        self.assertEqual(self.go("restart", 6), 0)
        self.assertEqual(self.go("pause", 4), 4)
        self.assertTrue(self.e.paused)


if __name__ == "__main__":
    unittest.main()
