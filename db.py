"""Progress database for the Spanish oral-exam study tool.

Stores every practice attempt, per-session info, and an SM-2 spaced
repetition schedule per script line. Stdlib sqlite3 only.

Times are Unix timestamps (float seconds). Every write/read that depends on
"now" accepts an optional now= / ts= argument so tests are deterministic.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parent
DEFAULT_PATH = PROJECT / "progress.db"
DAY = 86400.0
RECENT_N = 5          # attempts used for the "recent" average accuracy
PERFECT = 0.999       # accuracy at or above this counts as perfect

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    script   TEXT NOT NULL,
    role     TEXT NOT NULL,
    level    TEXT,
    started  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS attempts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  INTEGER REFERENCES sessions(id),
    script      TEXT NOT NULL,
    turn_n      INTEGER NOT NULL,
    target      TEXT,
    heard       TEXT,
    accuracy    REAL NOT NULL,
    hint_used   INTEGER NOT NULL,
    hesitation  REAL,
    wpm         REAL,
    missing     TEXT,
    substituted TEXT,
    extra       TEXT,
    mode        TEXT NOT NULL DEFAULT 'play',
    ts          REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attempts_line ON attempts(script, turn_n, ts);
CREATE INDEX IF NOT EXISTS idx_attempts_session ON attempts(session_id);
CREATE TABLE IF NOT EXISTS review (
    script       TEXT NOT NULL,
    turn_n       INTEGER NOT NULL,
    ease         REAL NOT NULL DEFAULT 2.5,
    interval     REAL NOT NULL DEFAULT 0,
    repetitions  INTEGER NOT NULL DEFAULT 0,
    due          REAL NOT NULL,
    last_quality INTEGER,
    updated      REAL NOT NULL,
    PRIMARY KEY (script, turn_n)
);
"""


def quality_from(accuracy: float, hint_used: bool) -> int:
    """Map one attempt to an SM-2 quality grade (0..5)."""
    if accuracy >= PERFECT:
        return 3 if hint_used else 5
    if accuracy >= 0.8:
        return 3
    if accuracy >= 0.5:
        return 2
    return 1


def sm2(ease: float, interval: float, reps: int, quality: int):
    """One SM-2 step. Returns (ease, interval_days, repetitions).

    quality < 3 = lapse: repetitions reset, review again in 1 day.
    Otherwise intervals go 1 day, 6 days, then previous * ease.
    Ease uses the SM-2 update formula, floored at 1.3, but (like Anki) it is
    applied on lapses too, so lines that keep failing get shorter intervals.
    """
    q = max(0, min(5, int(quality)))
    if q < 3:
        reps, interval = 0, 1.0
    else:
        reps += 1
        if reps == 1:
            interval = 1.0
        elif reps == 2:
            interval = 6.0
        else:
            interval = round(interval * ease, 2)
    ease = max(1.3, ease + 0.1 - (5 - q) * (0.08 + (5 - q) * 0.02))
    return ease, interval, reps


def _avg(values):
    vals = [v for v in values if v is not None]
    return sum(vals) / len(vals) if vals else 0.0


class DB:
    def __init__(self, path=DEFAULT_PATH):
        self.path = Path(path)
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self):
        self.conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ---- writes -----------------------------------------------------------

    def start_session(self, script, role, level, now=None) -> int:
        cur = self.conn.execute(
            "INSERT INTO sessions(script, role, level, started) VALUES (?,?,?,?)",
            (script, role, str(level) if level is not None else None,
             time.time() if now is None else now))
        self.conn.commit()
        return cur.lastrowid

    def log_line(self, session_id, script, turn_n, target, heard, accuracy,
                 hint_used, hesitation, wpm, missing, substituted, extra,
                 mode="play", ts=None) -> None:
        self.conn.execute(
            """INSERT INTO attempts(session_id, script, turn_n, target, heard,
               accuracy, hint_used, hesitation, wpm, missing, substituted,
               extra, mode, ts) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (session_id, script, int(turn_n), target, heard, float(accuracy),
             int(bool(hint_used)), hesitation, wpm,
             json.dumps(list(missing or []), ensure_ascii=False),
             json.dumps([list(p) for p in (substituted or [])], ensure_ascii=False),
             json.dumps(list(extra or []), ensure_ascii=False),
             mode, time.time() if ts is None else ts))
        self.conn.commit()

    def update_review(self, script, turn_n, quality: int, now=None) -> None:
        """Apply one SM-2 step to a line and store its next due date."""
        now = time.time() if now is None else now
        row = self.conn.execute(
            "SELECT ease, interval, repetitions FROM review WHERE script=? AND turn_n=?",
            (script, int(turn_n))).fetchone()
        ease, interval, reps = (row["ease"], row["interval"], row["repetitions"]) \
            if row else (2.5, 0.0, 0)
        ease, interval, reps = sm2(ease, interval, reps, quality)
        self.conn.execute(
            """INSERT INTO review(script, turn_n, ease, interval, repetitions,
                                  due, last_quality, updated)
               VALUES (?,?,?,?,?,?,?,?)
               ON CONFLICT(script, turn_n) DO UPDATE SET
                 ease=excluded.ease, interval=excluded.interval,
                 repetitions=excluded.repetitions, due=excluded.due,
                 last_quality=excluded.last_quality, updated=excluded.updated""",
            (script, int(turn_n), ease, interval, reps, now + interval * DAY,
             int(quality), now))
        self.conn.commit()

    # ---- reads ------------------------------------------------------------

    def review_state(self, script, turn_n):
        """SM-2 row for one line as a dict, or None if never reviewed."""
        row = self.conn.execute(
            "SELECT * FROM review WHERE script=? AND turn_n=?",
            (script, int(turn_n))).fetchone()
        return dict(row) if row else None

    def _line_aggregates(self, script=None):
        """Per-line aggregates over all attempts, joined with review state."""
        where, args = ("WHERE a.script=?", (script,)) if script else ("", ())
        rows = self.conn.execute(
            f"""SELECT a.script, a.turn_n, COUNT(*) AS attempts,
                       AVG(a.accuracy) AS avg_accuracy,
                       MAX(a.accuracy) AS best_accuracy,
                       SUM(a.hint_used) AS hints,
                       AVG(a.hesitation) AS avg_hesitation,
                       AVG(a.wpm) AS avg_wpm,
                       MAX(a.ts) AS last_ts,
                       r.ease, r.interval, r.repetitions, r.due,
                       r.last_quality
                FROM attempts a
                LEFT JOIN review r ON r.script=a.script AND r.turn_n=a.turn_n
                {where}
                GROUP BY a.script, a.turn_n
                ORDER BY a.script, a.turn_n""", args).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            recent = self.conn.execute(
                "SELECT accuracy FROM attempts WHERE script=? AND turn_n=? "
                "ORDER BY ts DESC, id DESC LIMIT ?",
                (d["script"], d["turn_n"], RECENT_N)).fetchall()
            d["recent_accuracy"] = _avg([x[0] for x in recent])
            d["last_accuracy"] = recent[0][0] if recent else None
            out.append(d)
        return out

    def weak_lines(self, limit=8, script=None, now=None) -> list[dict]:
        """Lines to drill next.

        Candidates: attempted lines that are due now (or have no review row
        yet), have never been said perfectly, whose most recent attempt was
        not perfect, or whose last graded try was not a clean recall (SM-2
        quality below 5: a lapse, an imperfect first try fixed on a retry, or
        a hint). For a word-for-word exam any slip keeps a line on the list
        until it is said perfectly, unaided, on the first try.
        Due lines come first; within each group the lowest recent average
        accuracy comes first. Never-attempted lines are excluded.
        """
        now = time.time() if now is None else now
        picks = []
        for d in self._line_aggregates(script):
            due_now = d["due"] is None or d["due"] <= now
            never_perfect = (d["best_accuracy"] or 0) < PERFECT
            last_imperfect = (d["last_accuracy"] or 0) < PERFECT
            not_clean = d["last_quality"] is not None and d["last_quality"] < 5
            if not (due_now or never_perfect or last_imperfect or not_clean):
                continue
            picks.append({
                "script": d["script"], "turn_n": d["turn_n"],
                "avg_accuracy": round(d["recent_accuracy"], 4),
                "attempts": d["attempts"], "due": d["due"],
                "due_now": due_now, "never_perfect": never_perfect,
            })
        picks.sort(key=lambda p: (not p["due_now"], p["avg_accuracy"],
                                  p["script"], p["turn_n"]))
        return picks[:limit]

    def session_summary(self, session_id) -> dict:
        sess = self.conn.execute("SELECT * FROM sessions WHERE id=?",
                                 (session_id,)).fetchone()
        rows = self.conn.execute(
            "SELECT * FROM attempts WHERE session_id=? ORDER BY ts, id",
            (session_id,)).fetchall()
        per_line = []
        for r in rows:
            d = dict(r)
            d["hint_used"] = bool(d["hint_used"])
            for k in ("missing", "substituted", "extra"):
                d[k] = json.loads(d[k]) if d[k] else []
            per_line.append(d)
        return {
            "session_id": session_id,
            "script": sess["script"] if sess else None,
            "role": sess["role"] if sess else None,
            "level": sess["level"] if sess else None,
            "lines": len(per_line),
            "avg_accuracy": _avg([d["accuracy"] for d in per_line]),
            "hints": sum(1 for d in per_line if d["hint_used"]),
            "avg_hesitation": _avg([d["hesitation"] for d in per_line]),
            "avg_wpm": _avg([d["wpm"] for d in per_line]),
            "perfect": sum(1 for d in per_line if d["accuracy"] >= PERFECT),
            "rows": per_line,
        }

    def stats(self, script=None) -> list[dict]:
        """Per-line aggregates: attempts, avg/best/recent/last accuracy, hints,
        avg hesitation and wpm, plus SM-2 ease/interval/repetitions/due."""
        return self._line_aggregates(script)
