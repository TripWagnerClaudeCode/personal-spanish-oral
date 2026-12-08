"""End-to-end test of study.py with a simulated mic (no microphone, no sound).

"Trip" is faked with the Kokoro voice em_santa, including deliberate mistakes,
and study.py runs as a real subprocess with --sim and a temp --db.

Run:  .venv\\Scripts\\python.exe tests\\sim_session.py   (Mac: .venv/bin/python tests/sim_session.py)
Exit code 0 = all checks passed. Needs the Kokoro voice files (setup downloads them).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from audio import missing_models, models_missing_msg  # noqa: E402
from db import DB  # noqa: E402

PY = sys.executable
SLUG = "las-vacaciones"
SCRIPT = json.loads((ROOT / "scripts" / f"{SLUG}.json").read_text(encoding="utf-8"))
LINE = {t["n"]: t["text"] for t in SCRIPT["turns"]}
A_TURNS = [t["n"] for t in SCRIPT["turns"] if t["speaker"] == "A"]
VARIANTS = json.loads((ROOT / "variants.json").read_text(encoding="utf-8"))[SLUG]

# Deliberate mistakes ("Trip" says these instead of the script line)
MISTAKE = {
    3: "Regular, tengo sueño. ¡Necesito ir de vacaciones!",          # missing "mucho"
    5: "¡Qué bien! ¿Fuiste a Italia el año pasado?",                 # francia -> italia
    7: "¿Con quién viajas mañana?",                                  # extra "mañana"
    13: "Voy al campo en Maine con mi familia.",                     # first try: half the line
}

failures: list[str] = []


def check(cond, msg):
    print(("  PASS  " if cond else "  FAIL  ") + msg)
    if not cond:
        failures.append(msg)


def say(text):
    return [["text", text]]


def run(args, plan, tmp, name):
    plan_path = Path(tmp) / f"{name}.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False), encoding="utf-8")
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    cmd = [PY, str(ROOT / "study.py")] + args + ["--sim", str(plan_path), "--no-color"]
    print(f"\n$ study.py {' '.join(args)}  (sim plan: {len(plan['listens'])} listens)")
    p = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True,
                       encoding="utf-8", timeout=900)
    print("-" * 70)
    print(p.stdout.rstrip())
    if p.stderr.strip():
        print("[stderr]\n" + p.stderr.rstrip())
    print("-" * 70)
    check(p.returncode == 0, f"{name}: study.py exited 0 (got {p.returncode})")
    return p.stdout


def rows_for(db, session_id):
    return db.session_summary(session_id)["rows"]


def last_session(db):
    return db.conn.execute("SELECT MAX(id) FROM sessions").fetchone()[0]


def main():
    if missing_models():
        print(f"CANNOT RUN: {models_missing_msg()}")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        dbp = str(Path(tmp) / "progress.db")

        # ---------------------------------------------------------- 1. play
        listens = []
        for n in A_TURNS:
            if n == 9:
                listens.append([["silence", 5.0], ["text", LINE[9]]])   # stall -> hint
            elif n == 11:
                listens.append(say("Otra vez."))                         # not scored
                listens.append(say(LINE[11]))
            elif n == 13:
                listens.append(say(MISTAKE[13]))                         # wrong, then [r]
                listens.append(say(LINE[13]))
            else:
                listens.append(say(MISTAKE.get(n, LINE[n])))
        # prompts appear after the non-perfect lines 3, 5, 7, 13 (in that order)
        plan = {"listens": listens, "keys": ["c", "c", "c", "r"], "loops": 1}
        out = run(["play", "vacaciones", "--role", "A", "--level", "cue", "--db", dbp],
                  plan, tmp, "play")

        db = DB(dbp)
        sid = last_session(db)
        rows = rows_for(db, sid)
        by = {}
        for r in rows:
            by.setdefault(r["turn_n"], []).append(r)
        print("\nChecks (play):")
        check(sorted(by) == A_TURNS, f"every A line was scored: {sorted(by)}")
        check(by[1][0]["accuracy"] == 1.0, f"line 1 perfect (heard {by[1][0]['heard']!r})")
        check("mucho" in by[3][0]["missing"],
              f"line 3 missing 'mucho' detected: missing={by[3][0]['missing']}")
        check(any(t == "francia" for t, _ in by[5][0]["substituted"]),
              f"line 5 substitution francia->? detected: {by[5][0]['substituted']}")
        check("mañana" in by[7][0]["extra"],
              f"line 7 extra 'mañana' detected: extra={by[7][0]['extra']}")
        check(by[9][0]["hint_used"] is True, "line 9 hint_used logged True after 5 s stall")
        check(by[9][0]["hesitation"] >= 4.0,
              f"line 9 hesitation >= 4 s (got {by[9][0]['hesitation']})")
        check(len(by[11]) == 1 and by[11][0]["accuracy"] == 1.0,
              f"line 11: 'otra vez' not scored, one perfect attempt ({[r['heard'] for r in by[11]]})")
        check("otra vez" in out.lower() and "repeating" in out,
              "line 11: 'otra vez' made Owen repeat his line")
        check(out.count("Owen: " + LINE[10]) == 2, "Owen's line 10 was said twice")
        check(len(by[13]) == 2 and by[13][0]["accuracy"] < 1.0 and by[13][1]["accuracy"] == 1.0,
              f"line 13 logged twice: wrong then perfect retry "
              f"({[round(r['accuracy'], 2) for r in by[13]]})")
        for n in A_TURNS:
            if n in (3, 5, 7, 13):
                continue
            r = by[n][-1]
            check(r["accuracy"] == 1.0,
                  f"line {n} perfect as intended (heard {r['heard']!r}; "
                  f"missing={r['missing']} sub={r['substituted']} extra={r['extra']})")
        for n in (3, 5, 7):
            r = by[n][0]
            errs = len(r["missing"]) + len(r["substituted"]) + len(r["extra"])
            check(errs == 1, f"line {n} has exactly the one intended error (heard {r['heard']!r})")
        check("SCORECARD" in out, "scorecard printed at the end of play")
        check(all(db.review_state(SLUG, n) for n in A_TURNS), "SM-2 review row for every A line")
        db.close()

        # ---------------------------------------------------------- 2. exam
        exam_db = str(Path(tmp) / "exam.db")
        plan = {"listens": [say(LINE[n]) for n in A_TURNS], "keys": []}
        out = run(["play", "vacaciones", "--level", "exam", "--deviate", "1.0", "--seed", "1",
                   "--db", exam_db], plan, tmp, "exam")
        print("\nChecks (exam):")
        check("SCORECARD" in out, "exam scorecard printed")
        check("off-script" in out, "scorecard lists Owen's off-script turns")
        b_turns = [t["n"] for t in SCRIPT["turns"] if t["speaker"] == "B"]
        used = [n for n in b_turns
                if any(f"Owen: {v}" in out for v in VARIANTS[str(n)]["variants"])]
        originals = [n for n in b_turns if f"Owen: {LINE[n]}\n" in out]
        check(len(used) == len(b_turns), f"Owen used a variant on every B turn ({used})")
        check(not originals, f"no original B line spoken at deviate 1.0 ({originals})")
        check("[r]etry" not in out and "hint:" not in out, "exam: no prompts, no hints")
        with DB(exam_db) as edb:
            erows = rows_for(edb, last_session(edb))
            check(len(erows) == 12, f"exam scored 12 lines (got {len(erows)})")
            bad = [(r["turn_n"], r["heard"]) for r in erows if r["accuracy"] < 1.0]
            check(not bad, f"exam lines strict vs script and all perfect ({bad})")

        # ---------------------------------------------------------- 3. drill
        # partner turns 14 and 16 -> my lines 15 and 17; free answer, then strict
        plan = {"listens": [say("Es muy bonito, hay montañas."), say(LINE[15]),
                            say("Vamos en auto."), say(LINE[17])], "keys": []}
        out = run(["drill", "vacaciones", "--from", "14", "--n", "2", "--seed", "3",
                   "--db", dbp], plan, tmp, "drill")
        print("\nChecks (drill):")
        check(out.count("covered ") == 2, "keyword coverage shown for both turns")
        check("back to the script:" in out, "drill returns to the script")
        check(any(f"Owen: {v}" in out for v in VARIANTS["14"]["variants"]),
              "Owen opened turn 14 with a variant")
        with DB(dbp) as ddb:
            drows = rows_for(ddb, last_session(ddb))
            check([r["turn_n"] for r in drows] == [15, 17] and
                  all(r["mode"] == "drill" for r in drows),
                  f"drill logged lines 15 and 17 with mode=drill "
                  f"({[(r['turn_n'], r['mode']) for r in drows]})")
            check(all(r["accuracy"] == 1.0 for r in drows),
                  f"drill strict lines perfect ({[r['heard'] for r in drows]})")
            weak = [w["turn_n"] for w in ddb.weak_lines(limit=100, script=SLUG)
                    if w["turn_n"] in A_TURNS]

        # ---------------------------------------------------------- 4. weak
        print(f"\nweak_lines order from the DB: {weak}")
        # 3, 5, 7: slips; 13: wrong first try (fixed on retry); 9: needed the hint.
        # None of them was a clean first-try perfect, so all stay weak.
        check(set(weak) == {3, 5, 7, 9, 13},
              f"weak lines are the slips 3,5,7, the retry-fixed 13 and the hinted 9 ({weak})")
        check(weak[-1] == 9, f"hinted-but-perfect line 9 ranks last ({weak})")
        order = weak[:3]
        plan = {"listens": [say(LINE[n]) for n in order], "keys": []}
        out = run(["weak", "--n", "3", "--script", "vacaciones", "--db", dbp], plan, tmp, "weak")
        print("\nChecks (weak):")
        listed = [int(x.split("#")[1].split()[0]) for x in out.splitlines()[0].split(", ")
                  if "#" in x] if out.startswith("Weak lines") else []
        check(listed == order, f"weak command picked {listed}, expected {order}")
        with DB(dbp) as wdb:
            wrows = rows_for(wdb, last_session(wdb))
            check([r["turn_n"] for r in wrows] == order and
                  all(r["mode"] == "weak" and r["accuracy"] == 1.0 for r in wrows),
                  f"weak drilled {[(r['turn_n'], r['mode'], r['accuracy']) for r in wrows]}")
            after = [w["turn_n"] for w in wdb.weak_lines(limit=100, script=SLUG)]
            check(not set(order) & set(after), f"fixed lines leave the weak list ({after})")

        # ------------------------------------------------- 5. role B (you are Owen)
        plan = {"listens": [say(LINE[2])], "keys": []}
        b_db = str(Path(tmp) / "role_b.db")
        out = run(["play", "vacaciones", "--role", "B", "--loop", "2", "--db", b_db],
                  plan, tmp, "role_b")
        print("\nChecks (role B):")
        check(f"Trip: {LINE[1]}" in out, "role B: the partner is called Trip")
        check("Owen:" not in out and "Partner:" not in out, "role B: no Owen / Partner label")
        with DB(b_db) as bdb:
            brows = rows_for(bdb, last_session(bdb))
            check([r["turn_n"] for r in brows] == [2],
                  f"role B: your line 2 was scored ({[(r['turn_n'], r['heard']) for r in brows]})")

        # ---------------------------------------------------------- 6. stats
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        p = subprocess.run([PY, str(ROOT / "study.py"), "stats", "--db", dbp], cwd=ROOT,
                           env=env, capture_output=True, text=True, encoding="utf-8")
        print("\n$ study.py stats\n" + p.stdout.rstrip())
        check(p.returncode == 0 and "las-vacaciones" in p.stdout, "stats table printed")

    print()
    if failures:
        print(f"FAILED {len(failures)} check(s):")
        for f in failures:
            print("  - " + f)
        return 1
    print("ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
