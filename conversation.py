"""Conversation engine: run a script as one continuous spoken dialogue.

The partner (Kokoro) speaks his line, you answer, he answers you straight away,
and so on to the end. Each of your lines is scored in the background
(align.py) and logged (db.py); nothing stops the conversation unless you ask
it to (Config.stop_on_mistake) or press a control.

Controls can arrive at ANY moment (while the partner speaks, while you speak,
while paused) through Bus.send():

    back      go back one exchange: partner's cue, then your previous line
    retry     say your current line (or the one you just said) again
    otra_vez  partner repeats his last line (also by saying "otra vez")
    skip      skip your line (logged as 0%) / skip the partner's line
    continue  partner speaking: go to your turn; you speaking: done, check me
              now; paused or after a mistake: carry on
    hint      show more of your line (each press shows more)
    hear      hear your line read correctly
    pause / resume, stop, restart

The engine never touches the window: it posts events on Bus.events (see the
GUI's ev_* handlers) and is fully testable with a simulated mic
(Config.sim = {"listens": [...], "commands": [...]}).
"""
from __future__ import annotations

import queue
import random
import sys
import time
import traceback
from dataclasses import dataclass, field

import numpy as np

import study
from align import align, is_command, keyword_coverage, normalize_words

PARTNER_VOICE = study.PARTNER_VOICE
ME_VOICE = study.ME_VOICE
NAMES = study.NAMES          # {"A": "Trip", "B": "Owen"}
ME_KINDS = ("me", "free")
SAYS_KINDS = ("partner", "free")


def error_text(e: BaseException) -> str:
    """What the window shows (its last line) and logs for an error that ended
    a run: the fix for problems the user can solve, else the traceback."""
    audio = sys.modules.get("audio")
    if audio is not None and isinstance(e, audio.UserError):
        return str(e)
    if type(e).__name__ == "PortAudioError":
        return (f"Microphone or headset not available ({e}). "
                "Plug the headset in or pick another microphone.")
    if isinstance(e, ImportError) and "DLL load failed" in str(e):
        # onnxruntime / ctranslate2 need the Visual C++ runtime, which a fresh
        # Windows may not have yet
        return (f"{e}\nA Windows component the speech models need is missing. Install "
                "the Microsoft Visual C++ Redistributable (x64) from "
                "https://aka.ms/vs/17/release/vc_redist.x64.exe, then open Spanish "
                "Practice again.")
    return "".join(traceback.format_exception(type(e), e, e.__traceback__, limit=5))


class Interrupt(Exception):
    """A control arrived that changes what happens next."""

    def __init__(self, cmd: str):
        super().__init__(cmd)
        self.cmd = cmd


class StopRun(Exception):
    pass


@dataclass
class Config:
    script: str = "las-vacaciones"
    role: str = "A"                 # who YOU are: A = Trip, B = Owen
    level: str = "cue"              # readalong | cue | blank | exam
    mode: str = "script"            # script | weak | drill | lines
    leniency: str = "memorization"  # strict | balanced | memorization
    pause: float | None = None      # silence that ends your line; None = auto
    hint_after: float = 4.0         # seconds of silence before a hint; 0 = never
    feedback: str = "live"          # live (score each line) | end (review only)
    stop_on_mistake: bool = False
    deviate: float = 0.2            # exam: chance the partner rewords a line
    seed: int | None = None
    start: int | None = None        # script/drill: first turn number
    end: int | None = None          # script/drill: last turn number
    lines: list = field(default_factory=list)   # lines mode: [(slug, turn_n)]
    weak_n: int = 8
    device: str | None = None
    db: str | None = None
    model: str = "small"
    audio: bool = True
    speed: float = 1.0              # partner's speaking speed (Kokoro; 1.0 = normal)
    sim: dict | None = None         # test plan (simulated mic, no sound)


class Bus:
    """Engine -> window events; window -> engine controls."""

    def __init__(self):
        self.events: queue.Queue = queue.Queue()
        self.commands: queue.Queue = queue.Queue()

    def post(self, kind, **data):
        self.events.put((kind, data))

    def send(self, cmd: str):
        self.commands.put(cmd)


@dataclass
class Item:
    kind: str                     # partner | me | free | label
    slug: str = ""
    turn: dict | None = None
    text: str = ""                # what the partner says, or the label text
    who: str = ""
    off_script: bool = False
    reply: dict | None = None     # free (drill): your scripted reply turn


class ListenSource:
    """What the Listener reads: the mic (or sim) chunks, with controls checked
    every 32 ms, the level meter fed, and "continue" ending your turn now."""

    def __init__(self, engine, inner):
        self.engine = engine
        self.inner = inner

    def chunks(self):
        from audio import CHUNK
        zeros = np.zeros(CHUNK, dtype=np.float32)
        n = 0
        for chunk in self.inner.chunks():
            self.engine.poll()
            if self.engine.finish_now:
                while True:            # silence: the Listener ends the turn now
                    yield zeros
            n += 1
            if not self.engine.sim and n % 2 == 0:
                self.engine.post("level", value=float(np.sqrt(np.mean(chunk * chunk))))
            yield chunk


class Engine:
    def __init__(self, cfg: Config, bus: Bus):
        self.cfg = cfg
        self.bus = bus
        self.sim = cfg.sim is not None
        self.rng = random.Random(cfg.seed)
        self.items: list[Item] = []
        self.attempts: dict[int, list[dict]] = {}
        self.hint_words: dict[int, int] = {}
        self.hint_flag: dict[int, bool] = {}
        self.paused = False
        self.pause_reason = ""
        self.state = "idle"
        self.cur = 0
        self.finish_now = False
        self.session = None
        self.db = None
        self.source = None
        self._clips: dict = {}
        plan = cfg.sim or {}
        self.sim_listens = list(plan.get("listens", []))
        self.sim_cmds = list(plan.get("commands", []))

    # ------------------------------------------------------------------ util
    def post(self, kind, **data):
        self.bus.post(kind, **data)

    def status(self, state, text=None, **extra):
        self.state = state
        self.post("status", state=state, text=text, **extra)

    @property
    def exam(self):
        return self.cfg.level == "exam"

    def kind(self, i):
        return self.items[i].kind if 0 <= i < len(self.items) else None

    def prev_index(self, i, kinds, inclusive=False):
        j = i if inclusive else i - 1
        while j >= 0:
            if self.items[j].kind in kinds:
                return j
            j -= 1
        return None

    def next_index(self, i, kinds):
        for j in range(max(i, 0), len(self.items)):
            if self.items[j].kind in kinds:
                return j
        return None

    def cue_for(self, text):
        lv = self.cfg.level
        if lv == "readalong":
            return text
        if lv == "cue":
            return study.first_words(text, study.cue_count(text))
        return ""

    def pause_for(self, target):
        if self.cfg.pause:
            return self.cfg.pause
        return min(study.MAX_PAUSE, study.END_SILENCE + study.PAUSE_PER_WORD * len(target.split()))

    # ------------------------------------------------------------ the script
    def build_items(self):
        cfg = self.cfg
        variants = study.load_variants()
        items: list[Item] = []
        if cfg.mode in ("script", "drill"):
            slug = study.resolve_slug(cfg.script)
            turns = study.load_script(slug)["turns"]
            lo = cfg.start or turns[0]["n"]
            hi = cfg.end or turns[-1]["n"]
            me = cfg.role
            if cfg.mode == "script":
                picked = [t for t in turns if lo <= t["n"] <= hi]
                if picked and picked[0]["speaker"] == me:   # start on your line: add the cue
                    before = [t for t in turns if t["n"] < picked[0]["n"] and t["speaker"] != me]
                    if before:
                        picked.insert(0, before[-1])
                section = None
                for t in picked:
                    if t.get("section") and t["section"] != section:
                        section = t["section"]
                        items.append(Item("label", slug, text=section.split(" | ")[0]))
                    if t["speaker"] == me:
                        items.append(Item("me", slug, t, who="You"))
                    else:
                        text, off = t["text"], False
                        opts = variants.get(slug, {}).get(str(t["n"]), {}).get("variants", [])
                        if self.exam and opts and self.rng.random() < cfg.deviate:
                            text, off = self.rng.choice(opts), True
                        items.append(Item("partner", slug, t, text, NAMES[t["speaker"]], off))
            else:  # drill: partner goes off-script, you answer freely, then back to the script
                for a, b in zip(turns, turns[1:]):
                    if a["speaker"] != me and b["speaker"] == me and lo <= a["n"] <= hi:
                        opts = variants.get(slug, {}).get(str(a["n"]), {}).get("variants", [])
                        said = self.rng.choice(opts) if opts else a["text"]
                        items.append(Item("label", slug, text=f"Line {a['n']}: off-script"))
                        items.append(Item("free", slug, a, said, NAMES[a["speaker"]], True, b))
                        items.append(Item("label", slug, text="back to the script"))
                        items.append(Item("partner", slug, a, a["text"], NAMES[a["speaker"]]))
                        items.append(Item("me", slug, b, who="You"))
        else:  # weak / lines: each line with the partner line before it as the cue
            if cfg.mode == "weak":
                picks = [(w["script"], w["turn_n"]) for w in self.db.weak_lines(limit=1000)]
            else:
                picks = list(cfg.lines)
            cache = {}
            count = 0
            for slug, n in picks:
                if slug not in cache:
                    try:
                        cache[slug] = study.load_script(slug)["turns"]
                    except (FileNotFoundError, SystemExit):
                        continue
                turns = cache[slug]
                t = next((x for x in turns if x["n"] == n), None)
                if not t:
                    continue
                title = study.load_script(slug)["title"]
                items.append(Item("label", slug, text=f"{title} · line {n}"))
                prev = [x for x in turns if x["n"] < n and x["speaker"] != t["speaker"]]
                if prev:
                    items.append(Item("partner", slug, prev[-1], prev[-1]["text"],
                                      NAMES[prev[-1]["speaker"]]))
                items.append(Item("me", slug, t, who="You"))
                count += 1
                if cfg.mode == "weak" and count >= cfg.weak_n:
                    break
        self.items = items

    def describe(self, i):
        it = self.items[i]
        d = {"i": i, "kind": it.kind, "who": it.who, "text": it.text,
             "off_script": it.off_script, "slug": it.slug,
             "n": it.turn["n"] if it.turn else None,
             # English of the scripted line (for a reworded partner line: its meaning)
             "en": (it.turn or {}).get("en", "")}
        if it.kind == "me":
            d.update(target=it.turn["text"], cue=self.cue_for(it.turn["text"]),
                     hidden=self.cfg.level in ("blank", "exam"))
        if it.kind == "free":
            d.update(reply=it.reply["text"], reply_en=it.reply.get("en", ""))
        return d

    # ---------------------------------------------------------------- setup
    def setup(self):
        from db import DB
        self.db = DB(self.cfg.db) if self.cfg.db else DB()
        self.build_items()
        if not any(it.kind in ME_KINDS for it in self.items):
            msg = ("No weak lines right now. Run the whole script first, then come back."
                   if self.cfg.mode == "weak" else "There are no lines of yours in that range.")
            self.post("note", text=msg)
            raise StopRun
        self.post("items", items=[self.describe(i) for i in range(len(self.items))],
                  level=self.cfg.level, feedback=self.feedback, mode=self.cfg.mode)
        self.status("loading", "Loading speech models…")
        if not self.sim:
            import sounddevice as sd
            # None = the system default again (a mic picked for an earlier run stays set otherwise)
            sd.default.device = study.parse_device(self.cfg.device) if self.cfg.device else None
        from audio import TTS, Listener, MicSource, SimSource
        self.tts = TTS()
        from asr import ASR
        self.asr = ASR(self.cfg.model, prompt=study.NAMES_PROMPT)
        if not self.asr.cached():
            self.status("loading", "Downloading the speech model (first time only, a few "
                                   "hundred MB)…")
        self.asr._load()
        if self.cfg.audio:
            self.status("loading", "Preparing voices…")
            for it in self.items:
                if it.kind in SAYS_KINDS:
                    self.poll()
                    self.clip(it.text, PARTNER_VOICE)
        if self.sim:
            audio_items = [[tuple(seg) for seg in x] for x in self.sim_listens
                           if not isinstance(x, dict)]
            self.inner = SimSource(audio_items, tts=self.tts)
        else:
            self.inner = MicSource()
        h = self.cfg.hint_after
        stall = h if h and h > 0 else float("inf")
        self.listener = Listener(ListenSource(self, self.inner), stall=stall,
                                 max_wait=max(25.0, stall + 15.0) if stall != float("inf") else 25.0)
        slug = study.resolve_slug(self.cfg.script) if self.cfg.mode in ("script", "drill") \
            else self.cfg.mode
        level = self.cfg.level if self.cfg.mode == "script" else f"{self.cfg.mode}:{self.cfg.level}"
        self.session = self.db.start_session(slug, self.cfg.role, level)

    @property
    def feedback(self):
        return "end" if self.exam else self.cfg.feedback

    # ------------------------------------------------------------------ run
    def run(self):
        try:
            self.setup()
            with self.inner:
                self.loop()
        except StopRun:
            pass
        except Exception as e:
            self.post("error", text=error_text(e))
        finally:
            try:
                self.finish()
            except Exception as e:
                self.post("error", text=error_text(e))
            self.status("done")
            self.post("finished")

    def loop(self):
        i = 0
        while i < len(self.items):
            self.cur = i
            try:
                self.wait_if_paused()
                it = self.items[i]
                self.post("current", i=i)
                if it.kind == "label":
                    i += 1
                elif it.kind == "partner":
                    self.say(it.text, PARTNER_VOICE, row=i, who=it.who)
                    self.post("row", i=i, state="said")
                    i += 1
                elif it.kind == "me":
                    i = self.my_turn(i)
                else:
                    i = self.free_turn(i)
            except Interrupt as e:
                if self.kind(i) in ME_KINDS:
                    self.post("row", i=i, state="pending")   # this try was cut off
                i = self.handle(e.cmd, i)
        self.post("current", i=None)

    # -------------------------------------------------------------- controls
    def poll(self):
        """Check for controls without blocking. Raises Interrupt for ones that
        change what happens next; handles hint / continue-while-talking here."""
        while True:
            try:
                cmd = self.bus.commands.get_nowait()
            except queue.Empty:
                return
            if cmd == "hint":
                self.show_hint()
            elif cmd == "continue" and self.state == "listening":
                self.finish_now = True
            elif cmd == "continue" and self.state != "speaking":
                continue
            elif cmd == "resume":
                continue
            else:
                raise Interrupt(cmd)

    def wait_command(self):
        """Block until a control arrives (paused, or after a mistake)."""
        if self.sim and self.sim_cmds and self.sim_cmds[0] == "wait":
            self.sim_cmds.pop(0)            # test plans: hold here for real button presses
        elif self.sim:
            if self.sim_cmds:
                return self.sim_cmds.pop(0)
            if not self.sim_listens:        # plan used up: end rather than loop forever
                return "stop"
            return "resume" if self.state == "paused" else "continue"
        while True:
            try:
                cmd = self.bus.commands.get(timeout=0.1)
            except queue.Empty:
                continue
            if cmd == "hint":
                self.show_hint()
                continue
            return cmd

    def wait_if_paused(self):
        while self.paused:
            self.status("paused", self.pause_reason or "Paused. Press Resume (Space) to go on.")
            cmd = self.wait_command()
            if cmd in ("pause", "resume", "continue"):
                self.paused = False
            else:
                self.paused = False
                raise Interrupt(cmd)
        self.pause_reason = ""

    def handle(self, cmd, i):
        """Where to go next after control `cmd` arrived while at item i."""
        self.finish_now = False
        if cmd == "stop":
            raise StopRun
        if cmd == "pause":
            self.paused = True
            return i
        self.paused = False
        if cmd == "restart":
            self.post("reset")
            return 0
        if cmd == "otra_vez":
            p = self.prev_index(i, SAYS_KINDS, inclusive=True)
            return p if p is not None else i
        if cmd == "retry":
            m = i if self.kind(i) in ME_KINDS else self.prev_index(i, ME_KINDS)
            return m if m is not None else i
        if cmd == "back":
            m = self.prev_index(i, ME_KINDS)          # your previous line
            if m is None:                              # nothing before: replay this cue
                p = self.prev_index(i, SAYS_KINDS, inclusive=self.kind(i) in SAYS_KINDS)
                return p if p is not None else 0
            p = self.prev_index(m, SAYS_KINDS)
            return p if p is not None else m
        if cmd in ("skip", "continue"):
            if self.kind(i) == "me" and cmd == "skip":
                self.record_skip(i)
            return i + 1
        if cmd == "hear":
            m = i if self.kind(i) in ME_KINDS else (self.next_index(i, ME_KINDS)
                                                     if self.next_index(i, ME_KINDS) is not None
                                                     else self.prev_index(i, ME_KINDS))
            if m is not None:
                it = self.items[m]
                line = it.reply["text"] if it.kind == "free" else it.turn["text"]
                self.post("row", i=m, heard_line=True)
                try:
                    self.say(line, ME_VOICE, row=m, who="line")
                except Interrupt as e:
                    return self.handle(e.cmd, i)
            return i
        return i

    # ------------------------------------------------------------------ audio
    def clip(self, text, voice):
        speed = round(self.cfg.speed, 2)
        key = (text, voice, speed)
        if key not in self._clips:
            from audio import load_wav
            self._clips[key] = load_wav(self.tts.cached(text, voice, speed=speed))
        return self._clips[key]

    def say(self, text, voice, row=None, who=None):
        self.status("speaking", who=who, row=row)
        if not self.cfg.audio:
            self.poll()
            return
        import sounddevice as sd
        data, sr = self.clip(text, voice)
        self.inner.mute()
        try:
            sd.play(data, sr)
            end = time.monotonic() + len(data) / sr + 0.05
            while time.monotonic() < end:
                self.poll()
                time.sleep(0.03)
        finally:
            sd.stop()
            time.sleep(0.2)                 # the tail of the playback is not heard
            self.inner.unmute()
            self.inner.flush()

    def listen(self, i, target):
        """One listen for item i. Returns an Utterance or None."""
        self.finish_now = False
        popped_audio = False
        if self.sim:
            nxt = self.sim_listens.pop(0) if self.sim_listens else []
            if isinstance(nxt, dict):          # plan: a control pressed at this turn
                raise Interrupt(nxt["cmd"])
            popped_audio = True
        else:
            self.inner.flush()
        self.listener.end_silence = self.pause_for(target)
        self.status("listening", row=i)
        try:
            utt = self.listener.listen(on_stall=lambda: self.auto_hint(i))
        except Interrupt:
            self.post("row", i=i, state="pending")   # this try was cut off
            raise
        finally:
            if popped_audio:
                self.inner.next_item()
            self.post("level", value=0.0)
            self.finish_now = False
        self.status("thinking", "Checking…")
        return utt

    # ----------------------------------------------------------------- hints
    def hint_target(self):
        """The line of yours a hint is for: the current one or the next."""
        i = self.cur
        if self.kind(i) in ME_KINDS:
            return i
        return self.next_index(i, ME_KINDS)

    def show_hint(self, i=None):
        i = self.hint_target() if i is None else i
        if i is None:
            return
        if self.exam:
            self.post("note", text="No hints in an exam run.")
            return
        it = self.items[i]
        line = it.reply["text"] if it.kind == "free" else it.turn["text"]
        base = study.cue_count(line) if self.cfg.level == "cue" else 0
        if self.cfg.level == "readalong":
            base = len(line.split())
        k = self.hint_words.get(i, base) + study.CUE_WORDS
        self.hint_words[i] = k
        self.hint_flag[i] = True
        self.post("row", i=i, hint=study.first_words(line, k))

    def auto_hint(self, i):
        if self.cfg.level in ("cue", "blank") and i == self.cur:
            self.show_hint(i)

    # ------------------------------------------------------------ your turns
    def my_turn(self, i):
        it = self.items[i]
        target = it.turn["text"]
        self.hint_flag[i] = False
        self.post("row", i=i, state="listening")
        utt = self.listen(i, target)
        if utt is None:
            self.post("row", i=i, state="waiting")
            self.paused = True
            self.pause_reason = ("I didn't hear anything. Press Resume to try again, "
                                 "Skip to move on, or Hint.")
            return i
        heard = self.asr.transcribe(utt.audio)
        if heard and is_command(heard, "otra vez"):
            self.post("note", text=f"“{heard}”: repeating")
            raise Interrupt("otra_vez")
        res = align(target, heard, self.cfg.leniency)
        wpm = len(normalize_words(heard)) / utt.duration * 60 if utt.duration > 0.2 else 0.0
        hint = bool(self.hint_flag.get(i))
        att = {"heard": heard, "accuracy": res.accuracy, "perfect": res.perfect,
               "ops": [(o.kind, o.target, o.heard, o.soft_kind) for o in res.ops],
               "missing": res.missing, "substituted": [list(x) for x in res.substituted],
               "extra": res.extra, "hint": hint, "skipped": False,
               "hes": utt.hesitation, "wpm": wpm}
        self.attempts.setdefault(i, []).append(att)
        self.db.log_line(self.session, it.slug, it.turn["n"], target, heard, res.accuracy,
                         hint, round(utt.hesitation, 3), round(wpm, 1), res.missing,
                         res.substituted, res.extra, mode=self.log_mode)
        self.post("row", i=i, state="done", result=att, tries=len(self.attempts[i]))
        if not res.perfect and self.cfg.stop_on_mistake and not self.exam:
            return self.after_mistake(i)
        return i + 1

    def after_mistake(self, i):
        while True:
            self.status("waiting", "Not quite. Retry, hear your line, or continue.", row=i)
            cmd = self.wait_command()
            if cmd == "continue":
                return i + 1
            if cmd == "retry":
                return i
            if cmd == "hear":
                self.say(self.items[i].turn["text"], ME_VOICE, row=i, who="line")
                continue
            raise Interrupt(cmd)

    def free_turn(self, i):
        """Drill: the partner says a variant, you answer in your own words."""
        it = self.items[i]
        self.say(it.text, PARTNER_VOICE, row=i, who=it.who)
        self.post("row", i=i, state="listening")
        utt = self.listen(i, it.reply["text"])
        heard = self.asr.transcribe(utt.audio) if utt else ""
        if heard and is_command(heard, "otra vez"):
            raise Interrupt("otra_vez")
        keys = study.load_variants().get(it.slug, {}).get(str(it.reply["n"]), {}).get("keywords", [])
        cov, miss = keyword_coverage(keys, heard) if keys else ([], [])
        self.post("row", i=i, state="done",
                  free={"heard": heard, "covered": cov, "missed": miss})
        return i + 1

    def record_skip(self, i):
        it = self.items[i]
        target = it.turn["text"]
        att = {"heard": "", "accuracy": 0.0, "perfect": False, "ops": [], "missing": [],
               "substituted": [], "extra": [], "hint": bool(self.hint_flag.get(i)),
               "skipped": True, "hes": 0.0, "wpm": 0.0}
        self.attempts.setdefault(i, []).append(att)
        self.db.log_line(self.session, it.slug, it.turn["n"], target, "", 0.0, att["hint"],
                         0.0, 0.0, normalize_words(target), [], [], mode=self.log_mode)
        self.post("row", i=i, state="done", result=att, tries=len(self.attempts[i]))

    @property
    def log_mode(self):
        return {"script": "conversation"}.get(self.cfg.mode, self.cfg.mode)

    # ------------------------------------------------------------- the end
    def finish(self):
        """Spaced repetition once per line (graded on the first try, the honest
        recall) and the review data for the window."""
        if not self.db or not self.attempts:
            self.post("summary", rows=[], totals=None)
            return
        from db import quality_from
        rows, graded = [], set()
        for i in sorted(self.attempts):
            it = self.items[i]
            atts = self.attempts[i]
            first, last = atts[0], atts[-1]
            key = (it.slug, it.turn["n"])
            if key not in graded:
                graded.add(key)
                q = 1 if first["skipped"] else quality_from(first["accuracy"], first["hint"])
                self.db.update_review(it.slug, it.turn["n"], q)
            rows.append({"i": i, "slug": it.slug, "n": it.turn["n"], "text": it.turn["text"],
                         "attempts": atts, "first": first["accuracy"], "final": last["accuracy"],
                         "tries": len(atts), "hint": any(a["hint"] for a in atts),
                         "skipped": last["skipped"]})
        n = len(rows)
        spoken = [r["attempts"][0] for r in rows if not r["attempts"][0]["skipped"]]
        totals = {
            "lines": n,
            "first_perfect": sum(1 for r in rows if r["first"] >= 0.999),
            "final_perfect": sum(1 for r in rows if r["final"] >= 0.999),
            "first_avg": sum(r["first"] for r in rows) / n,
            "final_avg": sum(r["final"] for r in rows) / n,
            "hints": sum(1 for r in rows if r["hint"]),
            "skipped": sum(1 for r in rows if r["skipped"]),
            "hes": sum(a["hes"] for a in spoken) / len(spoken) if spoken else 0.0,
            "wpm": sum(a["wpm"] for a in spoken) / len(spoken) if spoken else 0.0,
            "off_script": [it.turn["n"] for it in self.items if it.kind == "partner" and it.off_script],
        }
        self.post("summary", rows=rows, totals=totals)
