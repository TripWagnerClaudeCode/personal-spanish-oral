"""Spanish oral-exam practice partner (SPAN 1100).

The computer plays your exam partner (Owen when you are A, Trip when you are B).
You say your lines word for word into the mic; each line is transcribed,
aligned against the script and scored.

    python study.py prepare all
    python study.py play vacaciones --level cue
    python study.py drill compras
    python study.py weak
    python study.py stats

See README.md for details.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parent
SCRIPTS = PROJECT / "scripts"
VARIANTS = PROJECT / "variants.json"

PARTNER_VOICE = "em_alex"   # the partner (either role)
ME_VOICE = "ef_dora"        # hints / "hear the line"
NAMES = {"A": "Trip", "B": "Owen"}   # who says role A / role B in the scripts
LEVELS = ("readalong", "cue", "blank", "exam")
CUE_WORDS = 3
MAX_WEAK_TRIES = 3
# Whisper initial prompt: the proper nouns in the scripts, so they are spelled
# right, plus "Hoy vendí cinco." (de-compras 24), which Whisper otherwise
# hears as the number 25 ("veinticinco").
NAMES_PROMPT = "Owen, Trip, Maine, Vermont, Francia. Hoy vendí cinco."
END_SILENCE = 1.5       # base seconds of silence that end a turn
PAUSE_PER_WORD = 0.075  # longer lines get a longer pause allowance ...
MAX_PAUSE = 3.0         # ... up to this many seconds


class QuitSession(Exception):
    """User pressed q."""


# ------------------------------------------------------------------ helpers
def setup_console():
    if os.name == "nt":
        os.system("")  # enables ANSI escape handling (VT mode) in the console
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass


def list_slugs() -> list[str]:
    return sorted(p.stem for p in SCRIPTS.glob("*.json"))


def resolve_slug(name: str) -> str:
    """Accept a slug, a unique prefix, or a unique substring ("compras")."""
    slugs = list_slugs()
    name = name.lower().strip()
    if name in slugs:
        return name
    for test in (lambda s: s.startswith(name), lambda s: name in s):
        hits = [s for s in slugs if test(s)]
        if len(hits) == 1:
            return hits[0]
        if len(hits) > 1:
            raise SystemExit(f"'{name}' is ambiguous: {', '.join(hits)}")
    raise SystemExit(f"no script matches '{name}'. Scripts: {', '.join(slugs)}")


def load_script(slug: str) -> dict:
    return json.loads((SCRIPTS / f"{slug}.json").read_text(encoding="utf-8"))


def load_variants() -> dict:
    if VARIANTS.exists():
        return json.loads(VARIANTS.read_text(encoding="utf-8"))
    return {}


def first_words(text: str, k: int) -> str:
    words = text.split()
    out = " ".join(words[:k])
    return out + (" …" if k < len(words) else "")


def cue_count(text: str) -> int:
    """How many words the cue level shows (never the whole line)."""
    n = len(text.split())
    return max(1, min(CUE_WORDS, n - 1))


def other(role: str) -> str:
    return "B" if role == "A" else "A"


def partner_of(role: str) -> str:
    """Name of the partner when you say `role`'s lines (A -> Owen, B -> Trip)."""
    return NAMES[other(role)]


def is_user_error(err) -> bool:
    """A problem the user can fix, whose message says how (audio.UserError)."""
    audio = sys.modules.get("audio")
    return audio is not None and isinstance(err, audio.UserError)


def parse_device(spec: str):
    """--device value -> sounddevice default.device: "4" or "1,4" (input,output)
    or a name substring."""
    parts = [x.strip() for x in str(spec).split(",")]
    vals = [int(x) if x.lstrip("-").isdigit() else x for x in parts]
    return vals[0] if len(vals) == 1 else (vals[0], vals[1])


def audio_errors() -> tuple:
    """Exception types that end a session with a message instead of a traceback:
    the mic/headset is unavailable, or another problem the user can fix
    (audio.UserError: mic blocked, voice files missing, ...)."""
    try:
        from audio import UserError
    except Exception:
        UserError = OSError
    try:
        import sounddevice as sd
        return (sd.PortAudioError, UserError)
    except Exception:  # sounddevice missing or PortAudio failed to load
        return (OSError, UserError)


def report_audio_error(app, err):
    if is_user_error(err):                  # blocked, went away, files missing: say what to do
        print(app.c(f"\n{err}", "red"))
        return
    print(app.c(f"\nMic/headset not available: {err}\n"
                "Plug in the headset, or pick devices with --device N "
                "(see `study.py devices`).", "red"))


class Painter:
    CODES = {"green": "32", "yellow": "33", "red": "31", "magenta": "35",
             "cyan": "36", "dim": "2", "bold": "1"}

    def __init__(self, enabled: bool):
        self.enabled = enabled

    def __call__(self, text, color):
        if not self.enabled:
            return text
        return f"\033[{self.CODES[color]}m{text}\033[0m"


# --------------------------------------------------------------------- app
class App:
    """Holds the audio/ASR/DB plumbing shared by every subcommand."""

    def __init__(self, args):
        from audio import TTS
        from db import DB
        self.args = args
        self.plan = None
        if getattr(args, "sim", None):
            self.plan = json.loads(Path(args.sim).read_text(encoding="utf-8"))
        self.sim = self.plan is not None
        no_audio = getattr(args, "no_audio", False)
        self.audio = not no_audio and (not self.sim or getattr(args, "audio", False))
        color = not getattr(args, "no_color", False) and sys.stdout is not None and sys.stdout.isatty() \
            and "NO_COLOR" not in os.environ
        self.c = Painter(color)
        self.color = color
        self.db = DB(args.db)
        self.tts = TTS()
        self.keys = list(self.plan.get("keys", [])) if self.sim else []
        self.rng = random.Random(getattr(args, "seed", None))
        self.variants = load_variants()
        self._asr = None
        self._listener = None
        self.source = None
        self.last_partner = None      # text the partner said most recently
        self.partner_name = NAMES["B"]
        self.retry_flags: list[bool] = []   # per logged attempt: was it a retry?
        self._next_is_retry = False
        self.pause = getattr(args, "pause", None)
        self.leniency = getattr(args, "leniency", None) or "strict"
        h = getattr(args, "hint_after", None)
        self.hint_after = 4.0 if h is None else h
        device = getattr(args, "device", None)
        if device is not None:
            import sounddevice as sd
            sd.default.device = parse_device(device)

    # ---- lazy heavy pieces ------------------------------------------------
    @property
    def asr(self):
        if self._asr is None:
            from asr import ASR
            self._asr = ASR(getattr(self.args, "model", "small"), prompt=NAMES_PROMPT)
        return self._asr

    def open_source(self):
        from audio import MicSource, SimSource, Listener, to16k, load_wav
        if self.sim:
            listens = []
            for item in self.plan.get("listens", []):
                segs = []
                for kind, val in item:
                    if kind == "wav":  # convenience: a recorded file
                        a, sr = load_wav(val)
                        segs.append(("audio", to16k(a, sr)))
                    else:
                        segs.append((kind, val))
                listens.append(segs)
            self.source = SimSource(listens, tts=self.tts)
        else:
            self.source = MicSource()
        # --hint-after 0 = never hint: push the stall time out of reach.
        stall = self.hint_after if self.hint_after > 0 else float("inf")
        max_wait = max(25.0, stall + 15.0) if stall != float("inf") else 25.0
        self._listener = Listener(self.source, end_silence=END_SILENCE, stall=stall,
                                  max_wait=max_wait)
        return self.source

    def warm_up(self):
        print(self.c("Loading speech models (first time takes a few seconds)...", "dim"),
              flush=True)
        self.asr._load()
        # Kokoro is not loaded here: clips come from cache/tts and TTS.cached()
        # loads the model lazily only if one is missing.

    # ---- input --------------------------------------------------------------
    def getkey(self, prompt: str, allowed: str) -> str:
        """Single keypress. Enter -> first allowed key's default 'c'."""
        print(prompt, end=" ", flush=True)
        if self.sim:
            k = self.keys.pop(0) if self.keys else "c"
            print(k)
            return k
        try:
            import msvcrt
        except ImportError:  # macOS / Linux
            return self._getkey_posix(allowed)
        while msvcrt.kbhit():          # drop keys pressed while listening/playing
            msvcrt.getwch()
        while True:
            ch = msvcrt.getwch()
            if ch in ("\x00", "\xe0"):  # arrow/function key: skip its scan code
                msvcrt.getwch()
                continue
            if ch == "\x03":
                print()
                raise KeyboardInterrupt
            if ch in ("\r", "\n"):
                ch = "c"
            ch = ch.lower()
            if ch in allowed:
                print(ch)
                return ch

    @staticmethod
    def _getkey_posix(allowed: str) -> str:
        """The msvcrt loop above for a macOS/Linux terminal: no Enter needed,
        keys typed while listening/playing are dropped, other keys ignored."""
        if not sys.stdin.isatty():      # piped input: one line per answer
            line = sys.stdin.readline()
            if not line:
                raise KeyboardInterrupt
            k = (line.strip().lower() or "c")[0]
            k = k if k in allowed else "c"
            print(k)
            return k
        import termios
        import tty
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        termios.tcflush(fd, termios.TCIFLUSH)   # drop keys pressed while listening/playing
        try:
            tty.setcbreak(fd)                   # one key at a time; Ctrl+C still works
            while True:
                data = os.read(fd, 32)          # unbuffered: leftovers never leak into the next prompt
                if not data or data[:1] == b"\x04":  # Ctrl+D
                    print()
                    raise KeyboardInterrupt
                if data[:1] == b"\x1b":         # arrow/function key: skip its sequence
                    continue
                ch = data[:1].decode("latin-1").lower()
                if ch in ("\r", "\n"):
                    ch = "c"
                if ch in allowed:
                    print(ch)
                    return ch
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)

    # ---- output -------------------------------------------------------------
    def speak(self, text: str, voice: str):
        if not self.audio:
            return
        from audio import play
        path = self.tts.cached(text, voice)
        src = self.source
        if src is not None:
            src.mute()
        try:
            play(path, enabled=True)
        finally:
            if src is not None:
                time.sleep(0.25)  # guard so the tail of the playback is not heard
                src.unmute()
                src.flush()

    def partner_say(self, text: str, label: str | None = None):
        label = label or self.partner_name
        print(f"{self.c(label + ':', 'cyan')} {text}", flush=True)
        self.last_partner = text
        self.speak(text, PARTNER_VOICE)

    # ---- listening ----------------------------------------------------------
    def listen_once(self, on_stall=None):
        if not self.sim:
            self.source.flush()
        print(self.c("  [listening...]", "dim"), flush=True)
        utt = self._listener.listen(on_stall=on_stall)
        if self.sim:
            self.source.next_item()
        return utt

    def hear(self, on_stall=None):
        """Listen until something that is not 'otra vez' is said.

        Returns (utterance or None, transcript). 'Otra vez' replays the
        partner's last line and is never scored.
        """
        from align import is_command
        while True:
            utt = self.listen_once(on_stall)
            if utt is None:
                print(self.c("  (no speech heard)", "dim"))
                return None, ""
            heard = self.asr.transcribe(utt.audio)
            if heard and is_command(heard, "otra vez"):
                print(self.c(f'  heard "{heard}" -> otra vez: repeating', "dim"))
                if self.last_partner:
                    self.partner_say(self.last_partner)
                else:
                    print(self.c("  (nothing to repeat yet)", "dim"))
                continue
            return utt, heard

    # ---- one scored attempt ---------------------------------------------------
    def show_line(self, text: str, level: str):
        if level == "readalong":
            shown = text
        elif level == "cue":
            shown = first_words(text, cue_count(text))
        else:
            shown = "(your line)"
        print(f"{self.c('You:', 'bold')} {shown}", flush=True)

    def attempt(self, slug, turn, level, session_id, mode):
        """Listen for one try at `turn` and score it strictly. Returns (res, hint)."""
        from align import align, normalize_words, render_diff
        target = turn["text"]
        hint = {"used": False}

        def on_stall():
            if level in ("exam", "readalong"):
                return  # exam: no help; readalong: the line is on screen
            k = cue_count(target) + CUE_WORDS if level == "cue" else CUE_WORDS
            words = first_words(target, k)
            print(f"  {self.c('hint:', 'yellow')} {words}", flush=True)
            hint["used"] = True
            if level == "blank":
                self.speak(" ".join(target.split()[:k]), ME_VOICE)

        self._listener.end_silence = self.pause_for(target)
        try:
            utt, heard = self.hear(on_stall)
        finally:
            self._listener.end_silence = END_SILENCE
        res = align(target, heard, self.leniency)
        hes = utt.hesitation if utt else self._listener.max_wait
        dur = utt.duration if utt else 0.0
        wpm = len(normalize_words(heard)) / dur * 60 if dur > 0.2 else 0.0
        print(f'  heard: "{heard}"')
        for ln in render_diff(res, color=self.color).splitlines():
            print("  " + ln)
        print(self.c(f"  hesitation {hes:.1f}s · {wpm:.0f} wpm"
                     + (" · hint used" if hint["used"] else ""), "dim"), flush=True)
        self.db.log_line(session_id, slug, turn["n"], target, heard, res.accuracy,
                         hint["used"], round(hes, 3), round(wpm, 1), res.missing,
                         res.substituted, res.extra, mode=mode)
        self.retry_flags.append(self._next_is_retry)
        self._next_is_retry = False
        return res, hint["used"]

    def pause_for(self, target: str) -> float:
        """Silence that ends a turn: --pause if given, else longer for long lines
        so a short mid-line pause to recall a word does not cut the attempt."""
        if self.pause is not None:
            return self.pause
        return min(MAX_PAUSE, END_SILENCE + PAUSE_PER_WORD * len(target.split()))

    def my_turn(self, slug, turn, level, session_id, mode="play", auto_retries=0):
        """Show the cue, score the line, offer retry/hear, update SM-2 once
        (graded on the first attempt, the honest recall)."""
        from db import quality_from
        self.show_line(turn["text"], level)
        res, hint = self.attempt(slug, turn, level, session_id, mode)
        quality = quality_from(res.accuracy, hint)
        tries = 1
        if auto_retries:  # weak drill: retry automatically until perfect
            while not res.perfect and tries < auto_retries:
                tries += 1
                print(self.c(f"  again ({tries}/{auto_retries}):", "yellow"))
                self.say_target(turn["text"])
                self.show_line(turn["text"], level)
                self._next_is_retry = True
                res, _ = self.attempt(slug, turn, level, session_id, mode)
        elif level != "exam":
            while not res.perfect:
                k = self.getkey("  [r]etry  [h]ear the line  [c]ontinue  [q]uit >", "rhcq")
                if k == "q":
                    raise QuitSession
                if k == "c":
                    break
                if k == "h":
                    self.say_target(turn["text"])
                    continue
                self.show_line(turn["text"], level)
                self._next_is_retry = True
                res, _ = self.attempt(slug, turn, level, session_id, mode)
        self.db.update_review(slug, turn["n"], quality)
        return res

    def say_target(self, text):
        print(f"  {self.c('line:', 'green')} {text}", flush=True)
        self.speak(text, ME_VOICE)

    # ---- scorecard ----------------------------------------------------------
    def scorecard(self, session_id, deviated=()):
        s = self.db.session_summary(session_id)
        print()
        print(self.c("=" * 56, "dim"))
        print(self.c(f"SCORECARD  {s['script']}  role {s['role']}  level {s['level']}", "bold"))
        print(self.c("=" * 56, "dim"))
        if not s["rows"]:
            print("  (no lines scored)")
            return s
        print(f"  {'turn':>4}  {'acc':>5}  {'hint':>4}  {'hes s':>5}  {'wpm':>4}  notes")
        flags = self.retry_flags if len(self.retry_flags) == len(s["rows"])             else [False] * len(s["rows"])
        for r, is_retry in zip(s["rows"], flags):
            notes = []
            if is_retry:
                notes.append("retry")
            if r["mode"] != "play":
                notes.append(r["mode"])
            if r["missing"]:
                notes.append("missing: " + " ".join(r["missing"]))
            if r["substituted"]:
                notes.append("wrong: " + ", ".join(f"{a}->{b}" for a, b in r["substituted"]))
            if r["extra"]:
                notes.append("extra: " + " ".join(r["extra"]))
            acc = f"{r['accuracy'] * 100:.0f}%"
            acc_c = self.c(f"{acc:>5}", "green" if r["accuracy"] >= 0.999 else "red")
            print(f"  {r['turn_n']:>4}  {acc_c}  {'yes' if r['hint_used'] else '-':>4}  "
                  f"{(r['hesitation'] or 0):>5.1f}  {(r['wpm'] or 0):>4.0f}  {'; '.join(notes)}")
        print(self.c("-" * 56, "dim"))
        print(f"  attempts {s['lines']} · perfect {s['perfect']} · avg accuracy "
              f"{s['avg_accuracy'] * 100:.0f}% · hints {s['hints']} · avg hesitation "
              f"{s['avg_hesitation']:.1f}s · avg {s['avg_wpm']:.0f} wpm")
        firsts = [r for r, f in zip(s["rows"], flags) if not f]
        if len(firsts) != len(s["rows"]):
            n_perfect = sum(1 for r in firsts if r["accuracy"] >= 0.999)
            avg = sum(r["accuracy"] for r in firsts) / len(firsts) if firsts else 0.0
            print(f"  first try (what you recalled cold): {n_perfect}/{len(firsts)} perfect"
                  f" · avg {avg * 100:.0f}%")
        if deviated:
            print(f"  {self.partner_name} went off-script (variant) on turns: {', '.join(map(str, deviated))}")
        return s


# ------------------------------------------------------------------ commands
def cmd_prepare(args):
    from audio import TTS
    slugs = list_slugs() if args.script in (None, "all") else [resolve_slug(args.script)]
    variants = load_variants()
    tts = TTS()
    jobs = []
    for slug in slugs:
        for t in load_script(slug)["turns"]:
            text = t["text"]
            jobs.append((text, PARTNER_VOICE))           # partner (either role)
            jobs.append((text, ME_VOICE))                # hear the line
            for k in {CUE_WORDS, cue_count(text) + CUE_WORDS}:
                jobs.append((" ".join(text.split()[:k]), ME_VOICE))  # spoken hints
            for v in variants.get(slug, {}).get(str(t["n"]), {}).get("variants", []):
                jobs.append((v, PARTNER_VOICE))
    jobs = list(dict.fromkeys(jobs))
    print(f"Preparing {len(jobs)} clips for {', '.join(slugs)} (cached ones are skipped)")
    t0 = time.time()
    before = tts.generated
    for i, (text, voice) in enumerate(jobs, 1):
        tts.cached(text, voice)
        if i % 20 == 0 or i == len(jobs):
            print(f"  {i}/{len(jobs)}  ({tts.generated - before} new, {time.time() - t0:.0f}s)",
                  flush=True)
    print("Done.")


def turn_range(turns, args, role=None):
    """Turns selected by --loop N-M / --from N. If the range starts on your own
    line, the partner line just before it is included as the cue."""
    lo, hi = turns[0]["n"], turns[-1]["n"]
    if getattr(args, "loop", None):
        a, _, b = args.loop.partition("-")
        try:
            lo, hi = int(a), int(b or a)
        except ValueError:
            raise SystemExit("--loop expects N or N-M (for example --loop 9-13)")
    elif getattr(args, "from_", None):
        lo = args.from_
    picked = [t for t in turns if lo <= t["n"] <= hi]
    if picked and role is not None and picked[0]["speaker"] == role:
        before = [t for t in turns if t["n"] < picked[0]["n"] and t["speaker"] != role]
        if before:
            picked.insert(0, before[-1])
    return picked


def cmd_play(args):
    slug = resolve_slug(args.script)
    script = load_script(slug)
    role, level = args.role, args.level
    partner = other(role)
    deviate = args.deviate if args.deviate is not None else (0.2 if level == "exam" else 0.0)
    app = App(args)
    app.partner_name = partner_of(role)
    turns = turn_range(script["turns"], args, role)
    if not turns:
        raise SystemExit("no turns in that range")
    who = app.partner_name
    print(app.c(f"{script['title']}  ·  you are {role}  ·  level {level}"
                + (f"  ·  {who} improvises {deviate:.0%}" if level == "exam" and deviate else ""),
                "bold"))
    print(app.c(f'Say "otra vez" to hear {who} again. Ctrl+C to stop.', "dim"))
    variants = app.variants.get(slug, {})
    session = app.db.start_session(slug, role, level)
    deviated = []
    loops = int(app.plan.get("loops", 1)) if app.sim else None
    try:
        with app.open_source():
            app.warm_up()
            done = 0
            while True:
                section = None
                for t in turns:
                    if t.get("section") and t["section"] != section:
                        section = t["section"]
                        print(app.c(f"\n-- {section} --", "dim"))
                    if t["speaker"] == partner:
                        text = t["text"]
                        opts = variants.get(str(t["n"]), {}).get("variants", [])
                        if level == "exam" and opts and app.rng.random() < deviate:
                            text = app.rng.choice(opts)
                            deviated.append(t["n"])
                        app.partner_say(text)
                    else:
                        app.my_turn(slug, t, level, session)
                done += 1
                if not args.loop:
                    break
                if app.sim:
                    if done >= loops:
                        break
                    print(app.c(f"\n-- loop {done + 1} --", "dim"))
                    continue
                k = app.getkey("\n[Enter] loop again  [q] quit >", "cq")
                if k == "q":
                    break
    except (KeyboardInterrupt, QuitSession):
        print(app.c("\nStopped. Partial scorecard:", "yellow"))
    except audio_errors() as err:
        report_audio_error(app, err)
    app.scorecard(session, deviated)


def cmd_drill(args):
    from align import keyword_coverage
    slug = resolve_slug(args.script)
    script = load_script(slug)
    role = args.role
    partner = other(role)
    app = App(args)
    app.partner_name = partner_of(role)
    turns = script["turns"]
    var = app.variants.get(slug, {})
    pairs = [(turns[i], turns[i + 1]) for i in range(len(turns) - 1)
             if turns[i]["speaker"] == partner and turns[i + 1]["speaker"] == role
             and turns[i]["n"] >= (args.from_ or 0)]
    if args.n:
        pairs = pairs[:args.n]
    print(app.c(f"Recovery drill: {script['title']} · you are {role} · {len(pairs)} turns", "bold"))
    print(app.c(f"{app.partner_name} says something a little different. Answer naturally, "
                "then get back to the script.", "dim"))
    session = app.db.start_session(slug, role, "drill")
    try:
        with app.open_source():
            app.warm_up()
            for p, mine in pairs:
                opts = var.get(str(p["n"]), {}).get("variants", [])
                said = app.rng.choice(opts) if opts else p["text"]
                print(app.c(f"\n-- turn {p['n']} (off-script) --", "dim"))
                app.partner_say(said)
                print(f"{app.c('You:', 'bold')} (answer freely)")

                def on_stall(target=mine["text"]):
                    print(f"  {app.c('hint:', 'yellow')} {first_words(target, CUE_WORDS)}")

                _, heard = app.hear(on_stall)
                keys = var.get(str(mine["n"]), {}).get("keywords", [])
                print(f'  you said: "{heard}"')
                print(f"  script:   {mine['text']}")
                if keys:
                    cov, miss = keyword_coverage(keys, heard)
                    marks = [app.c("✓" + k, "green") for k in cov] + \
                            [app.c("✗" + k, "red") for k in miss]
                    print(f"  covered {len(cov)}/{len(keys)}: {'  '.join(marks)}")
                print(app.c("  back to the script:", "yellow"))
                app.partner_say(p["text"])
                app.my_turn(slug, mine, args.level, session, mode="drill")
    except (KeyboardInterrupt, QuitSession):
        print(app.c("\nStopped.", "yellow"))
    except audio_errors() as err:
        report_audio_error(app, err)
    app.scorecard(session)


def cmd_weak(args):
    slug = resolve_slug(args.script) if args.script else None
    app = App(args)
    role = args.role          # None = lines of either role
    picks = []
    other_role = 0            # weak lines skipped because of --role
    cache = {}
    for w in app.db.weak_lines(limit=100000, script=slug):
        if w["script"] not in cache:
            try:
                cache[w["script"]] = {t["n"]: t for t in load_script(w["script"])["turns"]}
            except FileNotFoundError:
                continue
        t = cache[w["script"]].get(w["turn_n"])
        if not t:
            continue
        if role is None or t["speaker"] == role:
            picks.append((w, t))
        else:
            other_role += 1
    picks = picks[:args.n]
    if not picks:
        if other_role:
            print(f"No weak lines for role {role}, but {other_role} for role "
                  f"{other(role)}: use --role {other(role)} (or leave --role out).")
        else:
            print("No weak lines right now. Run `study.py play vacaciones` "
                  "(or compras) first, then come back.")
        return
    print(app.c(f"Weak lines ({len(picks)}): " + ", ".join(
        f"{w['script']} #{w['turn_n']} ({w['avg_accuracy'] * 100:.0f}%)" for w, _ in picks), "bold"))
    roles = {t["speaker"] for _, t in picks}
    session = app.db.start_session(slug or "mixed",
                                   roles.pop() if len(roles) == 1 else "mixed",
                                   f"weak:{args.level}")
    try:
        with app.open_source():
            app.warm_up()
            for w, t in picks:
                turns = sorted(cache[w["script"]].values(), key=lambda x: x["n"])
                me = t["speaker"]
                prev = [x for x in turns if x["n"] < t["n"] and x["speaker"] != me]
                app.partner_name = partner_of(me)
                print(app.c(f"\n-- {w['script']} turn {t['n']} --", "dim"))
                if prev:
                    app.partner_say(prev[-1]["text"])
                else:
                    app.last_partner = None
                app.my_turn(w["script"], t, args.level, session, mode="weak",
                            auto_retries=MAX_WEAK_TRIES)
    except (KeyboardInterrupt, QuitSession):
        print(app.c("\nStopped.", "yellow"))
    except audio_errors() as err:
        report_audio_error(app, err)
    app.scorecard(session)


def cmd_stats(args):
    from db import DB
    slug = resolve_slug(args.script) if args.script else None
    db = DB(args.db)
    rows = db.stats(slug)
    if not rows:
        print("No attempts recorded yet.")
        return
    texts = {}
    now = time.time()
    print(f"{'script':<15} {'turn':>4} {'tries':>5} {'avg':>5} {'last':>5} {'hints':>5} "
          f"{'hes s':>5} {'wpm':>4} {'due':>8}  line")
    for r in rows:
        if r["script"] not in texts:
            try:
                texts[r["script"]] = {t["n"]: t["text"] for t in load_script(r["script"])["turns"]}
            except FileNotFoundError:
                texts[r["script"]] = {}
        due = r["due"]
        if due is None:
            due_s = "now"
        elif due <= now:
            due_s = "now"
        else:
            days = (due - now) / 86400
            due_s = f"{days:.0f}d" if days >= 0.95 else f"{days * 24:.0f}h"
        line = texts[r["script"]].get(r["turn_n"], "")
        line = line if len(line) <= 40 else line[:39] + "…"
        last = r["last_accuracy"] if r["last_accuracy"] is not None else 0
        print(f"{r['script']:<15} {r['turn_n']:>4} {r['attempts']:>5} "
              f"{r['avg_accuracy'] * 100:>4.0f}% {last * 100:>4.0f}% {r['hints'] or 0:>5} "
              f"{r['avg_hesitation'] or 0:>5.1f} {r['avg_wpm'] or 0:>4.0f} {due_s:>8}  {line}")


def cmd_devices(args):
    import sounddevice as sd
    print(sd.query_devices())
    print("\n> = default input, < = default output. Use --device N or --device IN,OUT.")


# ---------------------------------------------------------------------- cli
def build_parser():
    default_db = os.environ.get("STUDY_DB", str(PROJECT / "progress.db"))
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--db", default=default_db, help="progress database (env STUDY_DB)")
    common.add_argument("--no-color", action="store_true")

    session = argparse.ArgumentParser(add_help=False)
    session.add_argument("--no-audio", action="store_true", help="do not play any audio")
    session.add_argument("--audio", action="store_true", help="play audio even with --sim")
    session.add_argument("--sim", metavar="PLAN.json", help="simulated mic (testing)")
    session.add_argument("--model", default="small", help="Whisper model size")
    session.add_argument("--seed", type=int, default=None)
    session.add_argument("--device", metavar="N[,M]", default=None,
                         help="audio device: N for both, or IN,OUT (see `devices`)")
    session.add_argument("--pause", type=float, default=None, metavar="SEC",
                         help="silence that ends your line (default 1.5 s, longer "
                              "for long lines, max 3 s)")
    session.add_argument("--hint-after", type=float, default=4.0, metavar="SEC",
                         help="seconds of silence before a hint (0 = never; default 4)")
    session.add_argument("--leniency", choices=("strict", "balanced", "memorization"),
                         default="strict",
                         help="how much pronunciation is forgiven (missing/extra/"
                              "different words always count)")

    p = argparse.ArgumentParser(prog="study.py", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("prepare", parents=[common], help="pre-generate all voice clips")
    sp.add_argument("script", nargs="?", default="all")
    sp.set_defaults(func=cmd_prepare)

    sp = sub.add_parser("devices", help="list audio devices (for --device)")
    sp.set_defaults(func=cmd_devices)

    sp = sub.add_parser("play", parents=[common, session],
                        help="run through a script with your partner")
    sp.add_argument("script")
    sp.add_argument("--role", choices=("A", "B"), default="A",
                    help="your role: A (Trip) or B (Owen)")
    sp.add_argument("--level", choices=LEVELS, default="cue")
    sp.add_argument("--from", dest="from_", type=int, metavar="N")
    sp.add_argument("--loop", metavar="N-M")
    sp.add_argument("--deviate", type=float, default=None, metavar="P",
                    help="exam: chance your partner rewords a line (default 0.2 at exam level)")
    sp.set_defaults(func=cmd_play)

    sp = sub.add_parser("drill", parents=[common, session],
                        help="recovery drill: your partner goes off-script")
    sp.add_argument("script")
    sp.add_argument("--role", choices=("A", "B"), default="A",
                    help="your role: A (Trip) or B (Owen)")
    sp.add_argument("--level", choices=LEVELS, default="blank",
                    help="display level for the back-to-script line")
    sp.add_argument("--from", dest="from_", type=int, metavar="N")
    sp.add_argument("--n", type=int, default=None, help="number of turns to drill")
    sp.set_defaults(func=cmd_drill)

    sp = sub.add_parser("weak", parents=[common, session], help="drill your weakest lines")
    sp.add_argument("--n", type=int, default=8)
    sp.add_argument("--script")
    sp.add_argument("--level", choices=LEVELS, default="cue")
    sp.add_argument("--role", choices=("A", "B"), default=None,
                    help="only lines of this role (default: both)")
    sp.set_defaults(func=cmd_weak)

    sp = sub.add_parser("stats", parents=[common], help="per-line progress table")
    sp.add_argument("--script")
    sp.set_defaults(func=cmd_stats)
    return p


def main(argv=None):
    setup_console()
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
    except KeyboardInterrupt:
        print("\nBye.")
    except Exception as err:
        if not is_user_error(err):
            raise
        print(f"\n{err}", file=sys.stderr)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
