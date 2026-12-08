"""Spanish oral practice: the window.

Double-click "Spanish Practice" on the Desktop (runs .venv\\Scripts\\pythonw.exe
gui.py), or on a Mac "Spanish Practice.command" (.venv/bin/python gui.py). You speak the whole script; the partner (Kokoro) answers you as you
go. Every control is a button (with a key):

  ← Back · R Retry my line · O Otra vez · S Skip line · Enter Continue
  H Hint · L Hear my line · Space Pause/Resume · Esc Stop · Start over

The conversation itself runs in conversation.Engine on a worker thread; this
file only draws what the engine reports and sends it the button presses.

Testing without a mic:  gui.py --sim PLAN.json --db temp.db [--autostart]
"""
from __future__ import annotations

import argparse
import gc
import json
import os
import sys
import threading
import time
import traceback
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

import study
from conversation import Bus, Config, Engine

PROJECT = Path(__file__).resolve().parent
# The installed Windows app (SpanishPracticeSetup.exe, built with PyInstaller)
# keeps progress, settings and the log in the user's folder, so reinstalling or
# updating never touches them. A source install keeps them in this folder.
FROZEN = bool(getattr(sys, "frozen", False))
DATA = (Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Spanish Practice"
        if FROZEN else PROJECT)
SETTINGS = DATA / "gui_settings.json"
LOG = DATA / "gui.log"

DEFAULTS = {
    "script": "las-vacaciones", "role": "A", "level": "cue", "deviate": 20,
    "pause_auto": True, "pause": 2.0, "hint_never": False, "hint_after": 4.0,
    "leniency": "memorization", "feedback": "live", "stop_on_mistake": False,
    "show_partner": True, "device": "", "from": "", "to": "", "speed": 1.0,
    "show_en": True,
}

C = {
    "bg": "#f4f4f1", "panel": "#ffffff", "ink": "#1f2937", "muted": "#6b7280",
    "line": "#e5e7eb", "owen": "#0f766e", "you": "#1d4ed8", "ok": "#15803d",
    "soft": "#b45309", "bad": "#b91c1c", "extra": "#a21caf", "listen": "#dc2626",
    "cur": "#fff6dc",
}
MAC = sys.platform == "darwin"
TK9 = tk.TkVersion >= 9.0
FONT = "Helvetica Neue" if MAC else "Segoe UI"
# Font sizes were tuned on Windows, where 1 pt = 1.33 px; Tk on macOS draws
# 1 pt = 1 px, so everything came out ~25% smaller there.
MAC_FONT_SCALE = 1.2
# aqua push buttons have a fixed height and cannot hold the two-line control
# labels; aqua's Toolbutton grows to fit them
CTL_STYLE = "Ctl.Toolbutton" if MAC else "Ctl.TButton"

LEVELS = [("readalong", "Read-along", "your whole line on screen"),
          ("cue", "Cue", "only your first words"),
          ("blank", "Blank", "nothing on screen"),
          ("exam", "Exam run", "no help, {partner} may improvise")]
LENIENCY = [("strict", "Strict", "only accents/spelling forgiven"),
            ("balanced", "Balanced", "also one sound off"),
            ("memorization", "Memorization", "any word that sounds close")]

# (command, label, key shown, key bindings)
CONTROLS = [
    [("back", "⏮  Back", "Left arrow", ("<Left>",)),
     ("retry", "↻  Retry my line", "R", ("r", "R")),
     ("otra_vez", "⟳  Otra vez", "O", ("o", "O")),
     ("skip", "⏭  Skip line", "S", ("s", "S")),
     ("continue", "▶  Continue", "Enter", ("<Return>", "<Right>"))],
    [("hint", "?  Hint", "H", ("h", "H")),
     ("hear", "♪  Hear my line", "L", ("l", "L")),
     ("pause", "⏸  Pause", "Space", ("<space>",)),
     ("stop", "⏹  Stop", "Esc", ("<Escape>",)),
     ("restart", "⟲  Start over", "", ())],
]


# ---------------------------------------------------------------- settings
def load_settings() -> dict:
    s = dict(DEFAULTS)
    try:
        saved = json.loads(SETTINGS.read_text(encoding="utf-8"))
        s.update({k: v for k, v in saved.items() if k in DEFAULTS})
    except Exception:
        pass
    return s


def config_from_settings(s: dict, mode: str, db: str | None = None,
                         sim: dict | None = None, lines=None) -> Config:
    fr, to = str(s.get("from", "")).strip(), str(s.get("to", "")).strip()
    if (fr and not fr.isdigit()) or (to and not to.isdigit()):
        raise ValueError("Lines from/to must be numbers (or empty for the whole script).")
    return Config(
        script=s["script"], role=s["role"], level=s["level"], mode=mode,
        leniency=s["leniency"],
        pause=None if s["pause_auto"] else float(s["pause"]),
        hint_after=0.0 if s["hint_never"] else float(s["hint_after"]),
        feedback=s["feedback"], stop_on_mistake=bool(s["stop_on_mistake"]),
        deviate=int(s["deviate"]) / 100,
        start=int(fr) if fr and mode in ("script", "drill") else None,
        end=int(to) if to and mode in ("script", "drill") else None,
        lines=list(lines or []), device=device_spec(s["device"]), db=db,
        speed=float(s.get("speed", 1.0)),
        audio=sim is None, sim=sim)


# Microphones. Windows lists every mic once per host API (MME, Windows
# DirectSound, Windows WASAPI, Windows WDM-KS), MME cuts names to 31 characters,
# and WASAPI / WDM-KS entries usually cannot open at 16 kHz. So the list shows
# the default host API's mics (MME on Windows, Core Audio on a Mac) once each,
# under their full name, and a saved name is resolved to an entry that opens at
# 16 kHz mono, trying the default host API first.
MME_NAME_LEN = 31
MIC_ALIASES = ("microsoft sound mapper", "primary sound capture driver")  # = the default mic
HOSTAPI_ORDER = ("MME", "Windows DirectSound", "Core Audio")


def _sd(sd=None):
    if sd is None:
        import sounddevice as sd
    return sd


def same_mic(a: str, b: str) -> bool:
    """Two device names for the same mic: equal, or one is the other cut to
    MME's 31 characters."""
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    return len(short) == MME_NAME_LEN and long_.startswith(short)


def _inputs(sd):
    """[(index, device dict)] of every input device, any host API."""
    return [(i, d) for i, d in enumerate(sd.query_devices()) if d["max_input_channels"] > 0]


def _opens_16k(sd, i) -> bool:
    try:
        sd.check_input_settings(device=i, channels=1, dtype="float32", samplerate=16000)
        return True
    except Exception:
        return False


def _full_name(name, inputs):
    """MME's cut name -> the full name another host API reports, if unambiguous."""
    if len(name) != MME_NAME_LEN:
        return name
    longer = {d["name"] for _, d in inputs if len(d["name"]) > len(name)
              and d["name"].startswith(name)}
    return longer.pop() if len(longer) == 1 else name


def _resolve(sd, name):
    """Saved mic name -> (input index, output index) that opens at 16 kHz mono,
    or None. Output: the default output of the same host API (the system's
    default speakers / headset)."""
    api = sd.default.hostapi
    apis = sd.query_hostapis()
    order = lambda i, d: (d["hostapi"] != api,
                          HOSTAPI_ORDER.index(apis[d["hostapi"]]["name"])
                          if apis[d["hostapi"]]["name"] in HOSTAPI_ORDER else len(HOSTAPI_ORDER),
                          d["name"] != name, i)
    found = sorted(((i, d) for i, d in _inputs(sd) if same_mic(d["name"], name)),
                   key=lambda x: order(*x))
    for i, d in found:
        if _opens_16k(sd, i):
            out = apis[d["hostapi"]]["default_output_device"]
            if out is None or out < 0:
                out = apis[api]["default_output_device"]
            return i, out
    return None


def input_devices(sd=None):
    """[(label, saved value)]: "Default microphone", then each mic once. The
    name is saved, not the device number: numbers shift when headsets come and go."""
    out = [("Default microphone", "")]
    try:
        sd = _sd(sd)
        api = sd.default.hostapi
        inputs = _inputs(sd)
        for i, d in inputs:
            if d["hostapi"] != api or d["name"].lower().startswith(MIC_ALIASES):
                continue
            name = _full_name(d["name"], inputs)
            if any(same_mic(name, v) for _, v in out[1:]):
                continue
            if _resolve(sd, name) is not None:      # skip mics that cannot record at 16 kHz
                out.append((name, name))
    except Exception:
        pass
    return out


def device_spec(name: str, sd=None) -> str | None:
    """Saved microphone name -> "IN,OUT" device numbers for this run (None = the
    default mic, also when that mic is not connected now)."""
    if not name:
        return None
    try:
        found = _resolve(_sd(sd), name)
    except Exception:
        return None
    return f"{found[0]},{found[1]}" if found else None


# ------------------------------------------------------------------ window
class PracticeWindow:
    def __init__(self, root: tk.Tk, opts):
        self.root, self.opts = root, opts
        self.bus: Bus | None = None
        self.worker: threading.Thread | None = None
        self.settings = load_settings()
        self.scripts = {study.load_script(s)["title"]: s for s in study.list_slugs()}
        self.devices = input_devices()
        self.rows: list[dict] = []
        self.current = None
        self.paused = False
        self.state = "idle"
        self.feedback = "live"
        self.summary_rows: list[dict] = []
        self._shown_poll_error = False
        self._error_open = False    # a "Something went wrong" dialog is up
        self._errors_shown: set[str] = set()
        self._wheel_rest = 0        # Windows: wheel deltas below one notch, carried over
        # Pixel sizes below were set for 96 DPI. Windows at 125 % / 150 % display
        # scaling (the process is DPI-aware) draws fonts bigger, so they grow too.
        self.px = 1.0 if MAC else max(1.0, float(root.tk.call("tk", "scaling")) * 72 / 96)

        root.title("Spanish Oral Practice")
        root.report_callback_exception = self._tk_error
        if MAC:
            # the palette is light-only: in Dark Mode aqua draws labels white
            try:
                root.tk.call("::tk::unsupported::MacWindowStyle", "appearance", root._w, "aqua")
            except tk.TclError:
                pass
            root.tk.call("tk", "scaling", float(root.tk.call("tk", "scaling")) * MAC_FONT_SCALE)
            # a laptop screen is ~900 pt tall: keep the bottom buttons above the Dock
            w = min(1260, root.winfo_screenwidth() - 40)
            h = min(840, root.winfo_screenheight() - 150)
            root.geometry(f"{w}x{h}+{(root.winfo_screenwidth() - w) // 2}+0")
            root.minsize(min(1060, w), min(680, h))
            # Cmd+Q / Quit from the app menu would skip on_close (unsaved settings,
            # the run's scores) without this
            root.createcommand("::tk::mac::Quit", self.on_close)
        else:
            w, h, x, y, min_w, min_h = fit_window(work_area(root), self.px)
            root.geometry(f"{w}x{h}+{x}+{y}")
            root.minsize(min_w, min_h)
            root.bind("<Control-q>", lambda e: self.on_close())
            root.bind("<Control-Q>", lambda e: self.on_close())
        self._set_icon()
        root.configure(bg=C["bg"])
        self._style()
        self._build()
        self._bind_keys()
        self.set_status("idle")
        self.controls_enabled(False)
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        if MAC:  # opened from Terminal, the window would start behind it
            root.lift()
            root.attributes("-topmost", True)
            root.after(400, lambda: root.attributes("-topmost", False))
            root.focus_force()
        root.after(40, self.poll)
        if opts.autostart:
            root.after(300, lambda: self.start("script"))

    def S(self, n) -> int:
        """A size in pixels set for 96 DPI, at this screen's scaling."""
        return int(round(n * self.px))

    def _set_icon(self):
        """Window / taskbar / Dock icon: the .ico on Windows (sharp at every
        size), else (or if that fails) the PNG."""
        ico = PROJECT / "assets" / "icon.ico"
        if sys.platform == "win32" and ico.exists():
            try:
                self.root.iconbitmap(default=str(ico))
                return
            except tk.TclError:
                pass
        png = PROJECT / "assets" / "icon.png"
        if png.exists():
            try:
                self._icon = tk.PhotoImage(file=str(png))
                self.root.iconphoto(True, self._icon)
            except tk.TclError:
                pass

    def _tk_error(self, exc, val, tb):
        """An error in a button / key handler: log it and say so, instead of
        printing to a console that pythonw does not have."""
        text = "".join(traceback.format_exception(exc, val, tb))
        log_error(text)
        msg = f"Something went wrong: {val}"
        # one dialog at a time, each message once: an error that repeats (every
        # wheel step, every timer tick) is logged, not shown again and again
        if self._error_open or msg in self._errors_shown:
            return
        self._errors_shown.add(msg)
        self._error_open = True
        try:
            messagebox.showerror("Spanish practice", f"{msg}\n\nDetails are in {LOG}.")
        except Exception:
            pass
        finally:
            self._error_open = False

    # ---- look -------------------------------------------------------------
    def _style(self):
        st = ttk.Style()
        try:
            st.theme_use("vista" if sys.platform == "win32" else "aqua" if MAC else "clam")
        except tk.TclError:
            st.theme_use("clam")
        st.configure(".", font=(FONT, 10))
        st.configure("Side.TFrame", background=C["panel"])
        st.configure("Main.TFrame", background=C["bg"])
        st.configure("Side.TLabel", background=C["panel"], foreground=C["ink"])
        st.configure("Head.TLabel", background=C["panel"], foreground=C["muted"],
                     font=(FONT, 9, "bold"))
        st.configure("Title.TLabel", background=C["panel"], foreground=C["ink"],
                     font=(FONT, 16, "bold"))
        st.configure("Hint.TLabel", background=C["panel"], foreground=C["muted"],
                     font=(FONT, 9))
        st.configure("Main.TLabel", background=C["bg"], foreground=C["ink"])
        st.configure("Side.TRadiobutton", background=C["panel"], font=(FONT, 10))
        st.configure("Side.TCheckbutton", background=C["panel"], font=(FONT, 10))
        st.configure("Big.TButton", font=(FONT, 12, "bold"), padding=(10, 10))
        st.configure(CTL_STYLE, font=(FONT, 11), padding=(6, 7))
        st.configure("Treeview", font=(FONT, 10), rowheight=self.S(26))
        st.configure("Treeview.Heading", font=(FONT, 10, "bold"))
        st.configure("TNotebook.Tab", font=(FONT, 10), padding=(14, 6))

    # ---- layout -------------------------------------------------------------
    def _build(self):
        # left: setup (scrollable)
        wrap = tk.Frame(self.root, bg=C["panel"], width=self.S(340),
                        highlightthickness=1, highlightbackground=C["line"])
        wrap.pack(side="left", fill="y")
        wrap.pack_propagate(False)
        canvas = tk.Canvas(wrap, bg=C["panel"], highlightthickness=0, width=self.S(318),
                           yscrollincrement=20 if TK9 else 0)
        sbar = ttk.Scrollbar(wrap, orient="vertical", command=canvas.yview)
        side = ttk.Frame(canvas, style="Side.TFrame", padding=(18, 16))
        side.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=side, anchor="nw", width=self.S(318))
        canvas.configure(yscrollcommand=sbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        sbar.pack(side="right", fill="y")
        def wheel(e):
            if not self._over(wrap):
                return
            if TK9:      # 120 per notch on every platform; Tk's own widgets use -40
                self.root.tk.call("::tk::MouseWheel", str(canvas), "y", e.delta, -40.0)
            elif MAC:    # Tk 8.6 on macOS: small deltas (1, 2, ...)
                canvas.yview_scroll(-e.delta, "units")
            else:        # Tk 8.6 on Windows: 120 per notch; touchpads send less at a time
                self._wheel_rest += e.delta
                steps = int(self._wheel_rest / 120)
                if steps:
                    self._wheel_rest -= steps * 120
                    canvas.yview_scroll(-steps, "units")

        def wheel_here(e):
            # over a combobox / spinbox / slider the wheel scrolls the panel, and
            # does not change the script, the microphone or a number by accident
            wheel(e)
            return "break"

        def touchpad(e):   # Tk 9 on macOS: trackpad / Magic Mouse, in pixels
            if not self._over(wrap):
                return
            _, dy = self.root.tk.splitlist(
                self.root.tk.call("::tk::PreciseScrollDeltas", e.delta))
            full = max(1, side.winfo_height())
            canvas.yview_moveto(canvas.yview()[0] - int(dy) / full)

        def touchpad_here(e):
            # Tk 9's combobox / spinbox change their value on a two-finger swipe
            # too: scrolling the panel past them must not pick another script
            touchpad(e)
            return "break"

        self.root.bind_all("<MouseWheel>", wheel, add="+")
        if TK9:   # Tk 8.6 (Windows) has neither the event nor ::tk::PreciseScrollDeltas
            self.root.bind_all("<TouchpadScroll>", touchpad, add="+")
        self._build_side(side)
        todo = [side]
        while todo:
            w = todo.pop()
            todo.extend(w.winfo_children())
            if isinstance(w, (ttk.Combobox, ttk.Spinbox, ttk.Scale)):
                w.bind("<MouseWheel>", wheel_here)
                if TK9:
                    w.bind("<TouchpadScroll>", touchpad_here)

        # right: tabs
        right = ttk.Frame(self.root, style="Main.TFrame", padding=(12, 10, 12, 12))
        right.pack(side="left", fill="both", expand=True)
        self.nb = ttk.Notebook(right)
        self.nb.pack(fill="both", expand=True)
        self.tab_conv = ttk.Frame(self.nb, style="Main.TFrame", padding=(0, 8, 0, 0))
        self.tab_review = ttk.Frame(self.nb, style="Main.TFrame", padding=(0, 8, 0, 0))
        self.tab_prog = ttk.Frame(self.nb, style="Main.TFrame", padding=(0, 8, 0, 0))
        self.nb.add(self.tab_conv, text="Conversation")
        self.nb.add(self.tab_review, text="Review")
        self.nb.add(self.tab_prog, text="Progress")
        self.nb.bind("<<NotebookTabChanged>>", lambda e: self._tab_changed())
        self._build_conversation(self.tab_conv)
        self._build_review(self.tab_review)
        self._build_progress(self.tab_prog)

    def _over(self, widget):
        px, py = self.root.winfo_pointerxy()
        x, y = widget.winfo_rootx(), widget.winfo_rooty()
        return x <= px <= x + widget.winfo_width() and y <= py <= y + widget.winfo_height()

    def _head(self, f, text):
        ttk.Label(f, text=text.upper(), style="Head.TLabel").pack(anchor="w", pady=(14, 4))

    def _radio(self, f, var, val, name, info, cmd=None):
        row = ttk.Frame(f, style="Side.TFrame")
        row.pack(fill="x")
        ttk.Radiobutton(row, text=name, value=val, variable=var, command=cmd,
                        style="Side.TRadiobutton").pack(side="left")
        ttk.Label(row, text=info, style="Hint.TLabel").pack(side="left", padx=(6, 0))
        return row

    def _build_side(self, f):
        s = self.settings
        self.side_widgets = []
        ttk.Label(f, text="Práctica oral", style="Title.TLabel").pack(anchor="w")
        ttk.Label(f, text="Say your script out loud. Your partner answers you, "
                          "line after line, like the real exam.",
                  style="Hint.TLabel", wraplength=self.S(278)).pack(anchor="w")

        self.b_start = ttk.Button(f, text="▶  Start conversation", style="Big.TButton",
                                  command=lambda: self.start("script"))
        self.b_start.pack(fill="x", pady=(14, 0))
        row = ttk.Frame(f, style="Side.TFrame")
        row.pack(fill="x", pady=(6, 0))
        self.b_weak = ttk.Button(row, text="Weak lines", command=lambda: self.start("weak"))
        self.b_weak.pack(side="left", fill="x", expand=True)
        self.b_drill = ttk.Button(row, text="Recovery drill", command=lambda: self.start("drill"))
        self.b_drill.pack(side="left", fill="x", expand=True, padx=(6, 0))
        self.l_modes = ttk.Label(f, style="Hint.TLabel", wraplength=self.S(278), justify="left")
        self.l_modes.pack(anchor="w", pady=(6, 0))

        self._head(f, "Script")
        title = next((t for t, sl in self.scripts.items() if sl == s["script"]),
                     next(iter(self.scripts)))
        self.v_script = tk.StringVar(value=title)
        cb = ttk.Combobox(f, textvariable=self.v_script, values=list(self.scripts),
                          state="readonly", font=(FONT, 10))
        cb.pack(fill="x")
        self.side_widgets.append(cb)

        self._head(f, "You are")
        self.v_role = tk.StringVar(value=s["role"])
        row = ttk.Frame(f, style="Side.TFrame")
        row.pack(fill="x")
        for val in ("A", "B"):
            rb = ttk.Radiobutton(row, text=f"{study.NAMES[val]}  ({val})", value=val,
                                 variable=self.v_role, command=self._labels,
                                 style="Side.TRadiobutton")
            rb.pack(side="left", padx=(0, 18))
            self.side_widgets.append(rb)

        self._head(f, "Partner's voice")
        self.v_speed = tk.DoubleVar(value=float(s.get("speed", 1.0)))
        self.l_speed = ttk.Label(f, style="Side.TLabel")
        self.l_speed.pack(anchor="w")
        ttk.Scale(f, from_=0.6, to=1.2, variable=self.v_speed,
                  command=lambda v: self._labels()).pack(fill="x")
        ttk.Label(f, text="Slower = easier to follow. Works during a conversation too, "
                          "from his next line. A new speed takes a few seconds the first time.",
                  style="Hint.TLabel", wraplength=self.S(278)).pack(anchor="w")

        self._head(f, "Level")
        self.v_level = tk.StringVar(value=s["level"])
        for val, name, info in LEVELS:
            r = self._radio(f, self.v_level, val, name, info, self._labels)
            if val == "exam":
                self.exam_row = r
                self.exam_info = r.winfo_children()[-1]
        self.dev_box = ttk.Frame(f, style="Side.TFrame")
        self.v_dev = tk.IntVar(value=int(s["deviate"]))
        self.l_dev = ttk.Label(self.dev_box, style="Hint.TLabel")
        self.l_dev.pack(anchor="w")
        ttk.Scale(self.dev_box, from_=0, to=100, variable=self.v_dev,
                  command=lambda v: self._labels()).pack(fill="x")

        self._head(f, "Pronunciation")
        self.v_len = tk.StringVar(value=s["leniency"])
        for val, name, info in LENIENCY:
            self._radio(f, self.v_len, val, name, info)
        ttk.Label(f, text="Missing, extra or different words always count.",
                  style="Hint.TLabel", wraplength=self.S(278)).pack(anchor="w", pady=(2, 0))

        self._head(f, "Timing")
        self.v_pause_auto = tk.BooleanVar(value=s["pause_auto"])
        self.v_pause = tk.DoubleVar(value=float(s["pause"]))
        self.l_pause = ttk.Label(f, style="Side.TLabel")
        self.l_pause.pack(anchor="w")
        self.s_pause = ttk.Scale(f, from_=1.0, to=6.0, variable=self.v_pause,
                                 command=lambda v: self._labels())
        self.s_pause.pack(fill="x")
        ttk.Checkbutton(f, text="Auto (longer for long lines)", variable=self.v_pause_auto,
                        command=self._labels, style="Side.TCheckbutton").pack(anchor="w")
        ttk.Label(f, text="How long you can pause mid-line before your turn ends. "
                          "(Or press Continue when you're done.)",
                  style="Hint.TLabel", wraplength=self.S(278)).pack(anchor="w", pady=(0, 8))
        self.v_hint_never = tk.BooleanVar(value=s["hint_never"])
        self.v_hint = tk.DoubleVar(value=float(s["hint_after"]))
        self.l_hint = ttk.Label(f, style="Side.TLabel")
        self.l_hint.pack(anchor="w")
        self.s_hint = ttk.Scale(f, from_=2.0, to=15.0, variable=self.v_hint,
                                command=lambda v: self._labels())
        self.s_hint.pack(fill="x")
        ttk.Checkbutton(f, text="No automatic hints", variable=self.v_hint_never,
                        command=self._labels, style="Side.TCheckbutton").pack(anchor="w")

        self._head(f, "During the conversation")
        self.v_feedback = tk.StringVar(value=s["feedback"])
        self._radio(f, self.v_feedback, "live", "Score each line", "as I go")
        self._radio(f, self.v_feedback, "end", "Scores at the end", "review only")
        self.v_stop = tk.BooleanVar(value=s["stop_on_mistake"])
        ttk.Checkbutton(f, text="Stop me when I make a mistake", variable=self.v_stop,
                        style="Side.TCheckbutton").pack(anchor="w", pady=(4, 0))
        self.v_show = tk.BooleanVar(value=s["show_partner"])
        ttk.Checkbutton(f, text="Show my partner's lines", variable=self.v_show,
                        command=self.render_all, style="Side.TCheckbutton").pack(anchor="w")
        self.v_en = tk.BooleanVar(value=s.get("show_en", True))
        ttk.Checkbutton(f, text="Show the English once a line is said", variable=self.v_en,
                        command=self.render_all, style="Side.TCheckbutton").pack(anchor="w")

        self._head(f, "Lines (empty = whole script)")
        row = ttk.Frame(f, style="Side.TFrame")
        row.pack(fill="x")
        self.v_from = tk.StringVar(value=s["from"])
        self.v_to = tk.StringVar(value=s["to"])
        ttk.Label(row, text="from", style="Side.TLabel").pack(side="left")
        ttk.Spinbox(row, from_=1, to=99, width=4, textvariable=self.v_from).pack(side="left", padx=4)
        ttk.Label(row, text="to", style="Side.TLabel").pack(side="left")
        ttk.Spinbox(row, from_=1, to=99, width=4, textvariable=self.v_to).pack(side="left", padx=4)
        ttk.Button(row, text="Clear", width=6,
                   command=lambda: (self.v_from.set(""), self.v_to.set(""))).pack(side="left", padx=(6, 0))

        self._head(f, "Microphone")
        labels = [d[0] for d in self.devices]
        # same_mic: a name saved before (maybe cut to MME's 31 characters) still matches
        self.v_mic = tk.StringVar(value=next((d[0] for d in self.devices
                                              if s["device"] and same_mic(d[1], s["device"])),
                                             labels[0]))
        ttk.Combobox(f, textvariable=self.v_mic, values=labels, state="readonly").pack(fill="x")
        ttk.Label(f, text=" ", style="Hint.TLabel").pack()
        self._labels()

    def partner(self) -> str:
        """Who the partner is: Owen when you are Trip (A), Trip when you are Owen (B)."""
        return study.partner_of(self.v_role.get() if self.v_role.get() in study.NAMES else "A")

    def _labels(self):
        if self.v_level.get() == "exam":
            self.dev_box.pack(fill="x", pady=(2, 0), after=self.exam_row)
        else:
            self.dev_box.pack_forget()
        partner = self.partner()
        self.l_dev.configure(text=f"{partner} goes off-script on {self.v_dev.get()}% of his lines")
        self.exam_info.configure(text=dict((v, i) for v, _, i in LEVELS)["exam"]
                                 .format(partner=partner))
        self.l_modes.configure(text=f"Weak lines: your lowest scores, spaced repetition.  "
                                    f"Recovery drill: {partner} says it differently, you "
                                    "answer freely, then back to the script.")
        if self.v_pause_auto.get():
            self.l_pause.configure(text="Pause allowed mid-line: auto (1.5–3 s)")
            self.s_pause.state(["disabled"])
        else:
            self.l_pause.configure(text=f"Pause allowed mid-line: {self.v_pause.get():.1f} s")
            self.s_pause.state(["!disabled"])
        # snap to 0.05 steps so each speed is cached once
        sp = round(self.v_speed.get() * 20) / 20
        if self.running():                  # the engine reads it for each line
            self.engine.cfg.speed = sp
        self.l_speed.configure(text=f"Speed: {sp:.2f}×"
                                    + ("  (normal)" if abs(sp - 1) < 0.01 else
                                       "  (slower)" if sp < 1 else "  (faster)"))
        if self.v_hint_never.get():
            self.l_hint.configure(text="Hint after: never (use the Hint button)")
            self.s_hint.state(["disabled"])
        else:
            self.l_hint.configure(text=f"Hint after: {self.v_hint.get():.0f} s of silence")
            self.s_hint.state(["!disabled"])

    def _build_conversation(self, f):
        # status card
        card = tk.Frame(f, bg=C["panel"], highlightthickness=1, highlightbackground=C["line"])
        card.pack(fill="x")
        inner = tk.Frame(card, bg=C["panel"])
        inner.pack(fill="x", padx=16, pady=12)
        self.dot = tk.Canvas(inner, width=20, height=20, bg=C["panel"], highlightthickness=0)
        self.dot.pack(side="left")
        self.dot_id = self.dot.create_oval(3, 3, 17, 17, fill=C["muted"], outline="")
        texts = tk.Frame(inner, bg=C["panel"])
        texts.pack(side="left", padx=(10, 0), fill="x", expand=True)
        self.l_status = tk.Label(texts, text="", bg=C["panel"], fg=C["ink"],
                                 font=(FONT, 16, "bold"), anchor="w")
        self.l_status.pack(fill="x")
        self.l_note = tk.Label(texts, text="", bg=C["panel"], fg=C["muted"],
                               font=(FONT, 10), anchor="w")
        self.l_note.pack(fill="x")
        meter_box = tk.Frame(inner, bg=C["panel"])
        meter_box.pack(side="right")
        self.l_counter = tk.Label(meter_box, text="", bg=C["panel"], fg=C["muted"],
                                  font=(FONT, 10))
        self.l_counter.pack(anchor="e")
        mrow = tk.Frame(meter_box, bg=C["panel"])
        mrow.pack(anchor="e", pady=(4, 0))
        tk.Label(mrow, text="mic", bg=C["panel"], fg=C["muted"], font=(FONT, 9)).pack(side="left")
        self.meter = tk.Canvas(mrow, width=170, height=10, bg=C["line"], highlightthickness=0)
        self.meter.pack(side="left", padx=(6, 0))
        self.meter_bar = self.meter.create_rectangle(0, 0, 0, 10, fill=C["ok"], width=0)

        # controls (bottom)
        bar = tk.Frame(f, bg=C["bg"])
        bar.pack(side="bottom", fill="x", pady=(10, 0))
        self.btn = {}
        for r, row in enumerate(CONTROLS):
            for c, (cmd, label, key, _) in enumerate(row):
                text = f"{label}\n{key}" if key else f"{label}\n "
                b = ttk.Button(bar, text=text, style=CTL_STYLE, takefocus=False,
                               command=lambda k=cmd: self.send(k))
                b.grid(row=r, column=c, sticky="ew", padx=3, pady=3)
                self.btn[cmd] = b
        for c in range(5):
            bar.columnconfigure(c, weight=1, uniform="ctl")

        # the script
        box = tk.Frame(f, bg=C["panel"], highlightthickness=1, highlightbackground=C["line"])
        box.pack(fill="both", expand=True, pady=(10, 0))
        self.txt = tk.Text(box, wrap="word", bg=C["panel"], fg=C["ink"], relief="flat",
                           font=(FONT, 13), padx=26, pady=14, cursor="arrow",
                           state="disabled", spacing1=1, spacing3=1)
        sb = ttk.Scrollbar(box, command=self.txt.yview)
        self.txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.txt.pack(side="left", fill="both", expand=True)
        t = self.txt
        big = (FONT, 14)
        t.tag_configure("owen", foreground=C["owen"], font=(FONT, 10, "bold"), spacing1=12)
        t.tag_configure("you", foreground=C["you"], font=(FONT, 10, "bold"), spacing1=12)
        t.tag_configure("said", font=big)
        t.tag_configure("en", font=(FONT, 11), foreground=C["muted"], spacing1=3)
        t.tag_configure("cue", font=big, foreground="#374151")
        t.tag_configure("hidden", font=(FONT, 13, "italic"), foreground="#9ca3af")
        t.tag_configure("ok", foreground=C["ok"], font=big)
        t.tag_configure("soft", foreground=C["soft"], font=big)
        t.tag_configure("missing", foreground=C["bad"], font=(FONT, 14, "bold"))
        t.tag_configure("sub", foreground=C["bad"], font=(FONT, 14, "overstrike"))
        t.tag_configure("subheard", foreground=C["bad"], font=big)
        t.tag_configure("extra", foreground=C["extra"], font=big)
        t.tag_configure("chip_ok", foreground=C["ok"], font=(FONT, 10, "bold"))
        t.tag_configure("chip_bad", foreground=C["bad"], font=(FONT, 10, "bold"))
        t.tag_configure("chip", foreground=C["muted"], font=(FONT, 10))
        t.tag_configure("chip_listen", foreground=C["listen"], font=(FONT, 10, "bold"))
        t.tag_configure("meta", foreground=C["muted"], font=(FONT, 10))
        t.tag_configure("heard", foreground=C["muted"], font=(FONT, 10, "italic"))
        t.tag_configure("hint", foreground=C["soft"], font=(FONT, 12, "bold"))
        t.tag_configure("section", foreground=C["muted"], font=(FONT, 10, "bold"),
                        justify="center", spacing1=18, spacing3=2)
        t.tag_configure("cov_ok", foreground=C["ok"], font=(FONT, 11, "bold"))
        t.tag_configure("cov_bad", foreground=C["bad"], font=(FONT, 11, "bold"))
        t.tag_configure("cur", background=C["cur"])
        t.tag_lower("cur")
        self.welcome()

    def _build_review(self, f):
        top = ttk.Frame(f, style="Main.TFrame")
        top.pack(fill="x")
        self.l_rev_big = ttk.Label(top, text="No run yet.", style="Main.TLabel",
                                   font=(FONT, 16, "bold"))
        self.l_rev_big.pack(anchor="w")
        self.l_rev_small = ttk.Label(top, text="Finish or stop a conversation to see it here.",
                                     style="Main.TLabel", foreground=C["muted"])
        self.l_rev_small.pack(anchor="w", pady=(2, 8))
        btns = ttk.Frame(f, style="Main.TFrame")
        btns.pack(fill="x", pady=(0, 8))
        self.b_rev_sel = ttk.Button(btns, text="▶  Practice the selected lines",
                                    command=self.practice_selected)
        self.b_rev_sel.pack(side="left")
        self.b_rev_miss = ttk.Button(btns, text="▶  Practice everything I missed",
                                     command=self.practice_missed)
        self.b_rev_miss.pack(side="left", padx=6)
        self.b_rev_again = ttk.Button(btns, text="⟲  Whole script again",
                                      command=lambda: self.start("script"))
        self.b_rev_again.pack(side="left")
        pan = ttk.PanedWindow(f, orient="vertical")
        pan.pack(fill="both", expand=True)
        tf = ttk.Frame(pan)
        cols = ("line", "first", "final", "tries", "hint", "text")
        self.rtree = ttk.Treeview(tf, columns=cols, show="headings", selectmode="extended")
        for c, h, w in zip(cols, ("Line", "First try", "Final", "Tries", "Hint", "Your line"),
                           (60, 80, 70, 55, 50, 600)):
            self.rtree.heading(c, text=h)
            self.rtree.column(c, width=self.S(w), anchor="w" if c == "text" else "center",
                              stretch=(c == "text"))
        self.rtree.tag_configure("bad", foreground=C["bad"])
        self.rtree.tag_configure("good", foreground=C["ok"])
        self.rtree.tag_configure("fixed", foreground=C["soft"])
        sb = ttk.Scrollbar(tf, command=self.rtree.yview)
        self.rtree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.rtree.pack(fill="both", expand=True)
        self.rtree.bind("<<TreeviewSelect>>", lambda e: self.show_detail())
        pan.add(tf, weight=3)
        df = tk.Frame(pan, bg=C["panel"], highlightthickness=1, highlightbackground=C["line"])
        self.detail = tk.Text(df, wrap="word", bg=C["panel"], relief="flat", height=8,
                              font=(FONT, 12), padx=16, pady=10, state="disabled", cursor="arrow")
        self.detail.pack(fill="both", expand=True)
        for name in ("ok", "soft", "missing", "sub", "subheard", "extra", "meta", "heard",
                     "chip_ok", "chip_bad"):
            self.detail.tag_configure(name, **{k: self.txt.tag_cget(name, k)
                                               for k in ("foreground", "font")
                                               if self.txt.tag_cget(name, k)})
        pan.add(df, weight=2)

    def _build_progress(self, f):
        top = ttk.Frame(f, style="Main.TFrame")
        top.pack(fill="x", pady=(0, 8))
        self.l_prog = ttk.Label(top, text="", style="Main.TLabel", font=(FONT, 11))
        self.l_prog.pack(side="left")
        ttk.Button(top, text="Refresh", command=self.refresh_progress).pack(side="right")
        ttk.Button(top, text="▶  Practice weak lines",
                   command=lambda: self.start("weak")).pack(side="right", padx=6)
        cols = ("script", "line", "tries", "avg", "last", "hints", "hes", "wpm", "due", "text")
        heads = ("Script", "Line", "Tries", "Avg", "Last", "Hints", "Pause s", "WPM", "Due",
                 "Your line")
        widths = (120, 50, 50, 60, 60, 50, 65, 55, 60, 460)
        frame = ttk.Frame(f)
        frame.pack(fill="both", expand=True)
        self.ptree = ttk.Treeview(frame, columns=cols, show="headings")
        for c, h, w in zip(cols, heads, widths):
            self.ptree.heading(c, text=h)
            self.ptree.column(c, width=self.S(w), anchor="w" if c in ("script", "text") else "center",
                              stretch=(c == "text"))
        sb = ttk.Scrollbar(frame, command=self.ptree.yview)
        self.ptree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.ptree.pack(fill="both", expand=True)
        self.ptree.tag_configure("bad", foreground=C["bad"])
        self.ptree.tag_configure("good", foreground=C["ok"])

    def _bind_keys(self):
        for row in CONTROLS:
            for cmd, _, _, keys in row:
                for k in keys:
                    self.root.bind(k if k.startswith("<") else f"<KeyPress-{k}>",
                                   lambda e, c=cmd: self._key(c))

    def _key(self, cmd):
        focus = self.root.focus_get()
        if isinstance(focus, (tk.Entry, ttk.Entry, ttk.Spinbox, ttk.Combobox)):
            return None
        if self.running():
            self.send(cmd)
            return "break"
        return None

    def _tab_changed(self):
        if self.nb.select() == str(self.tab_prog):
            self.refresh_progress()

    # ---- script view -----------------------------------------------------------
    def welcome(self):
        t = self.txt
        t.configure(state="normal")
        t.delete("1.0", "end")
        t.insert("end", "\nPress  ▶ Start conversation.\n\n", "said")
        t.insert("end", "Your partner speaks through your headset. When the dot turns "
                        "red and it says “Your turn”, say your line. He answers you as soon "
                        "as you stop, so you go through the whole script like the real exam.\n\n"
                        "Your score lands on each of your lines as you go. Every control is "
                        "a button below, and has a key.\n", "meta")
        t.configure(state="disabled")

    def setup_rows(self, items):
        self.rows = [dict(d, state="pending", result=None, tries=0, hint=None, free=None)
                     for d in items]
        t = self.txt
        t.configure(state="normal")
        t.delete("1.0", "end")
        for i in range(len(self.rows)):
            t.mark_set(f"s{i}", "end-1c")
            t.mark_gravity(f"s{i}", "left")
            parts = self.row_parts(i)
            for text, tag in parts:
                t.insert("end-1c", text, *((tag,) if tag else ()))
            t.mark_set(f"e{i}", "end-1c")
            t.mark_gravity(f"e{i}", "left")
            t.insert("end-1c", "\n")
        t.configure(state="disabled")
        t.see("1.0")

    def render_row(self, i):
        if not (0 <= i < len(self.rows)):
            return
        t = self.txt
        t.configure(state="normal")
        start = t.index(f"s{i}")
        t.delete(f"s{i}", f"e{i}")
        n = 0
        for text, tag in self.row_parts(i):
            t.insert(f"{start} + {n} chars", text, *((tag,) if tag else ()))
            n += len(text)
        t.mark_set(f"e{i}", f"{start} + {n} chars")
        if i == self.current:
            t.tag_add("cur", f"s{i}", f"e{i}")
        t.configure(state="disabled")

    def render_all(self):
        for i in range(len(self.rows)):
            self.render_row(i)

    def row_parts(self, i):
        r = self.rows[i]
        k = r["kind"]
        if k == "label":
            return [(r["text"], "section")]
        show_partner = self.v_show.get()
        if k in ("partner", "free"):
            parts = [(r["who"].upper(), "owen")]
            if r["off_script"]:
                parts.append(("  · off-script", "meta"))
            parts.append(("\n", None))
            parts.append((r["text"] if show_partner else "(listen)",
                          "said" if show_partner else "hidden"))
            if r["state"] != "pending":     # he has said it
                parts += self.en_parts(r["en"], approx=r["off_script"])
            if k == "free":
                parts.append(("\nYOU", "you"))
                parts.append(("  · answer in your own words", "meta"))
                if r["state"] == "listening":
                    parts.append(("  ● listening", "chip_listen"))
                if r["hint"]:
                    parts.append((f"\nHint: {r['hint']}", "hint"))
                if r["free"]:
                    fr = r["free"]
                    parts.append((f"\nYou said: “{fr['heard']}”" if fr["heard"]
                                  else "\nYou said: nothing", "heard"))
                    parts.append((f"\nThe script says: {r['reply']}", "cue"))
                    parts += self.en_parts(r["reply_en"])
                    if fr["covered"] or fr["missed"]:
                        parts.append(("\nKey words:  ", "meta"))
                        for w in fr["covered"]:
                            parts.append((f"✓ {w}   ", "cov_ok"))
                        for w in fr["missed"]:
                            parts.append((f"✗ {w}   ", "cov_bad"))
            return parts
        # your line
        parts = [("YOU", "you")]
        res = r["result"]
        if r["state"] == "listening":
            parts.append(("  ● your turn", "chip_listen"))
        elif r["state"] == "waiting":
            parts.append(("  ● waiting for you", "chip_listen"))
        elif res is not None:
            if res["skipped"]:
                parts.append(("  skipped", "chip_bad"))
            elif self.feedback == "live":
                parts.append((f"  ✓ {res['accuracy']:.0%}" if res["perfect"]
                              else f"  ✗ {res['accuracy']:.0%}",
                              "chip_ok" if res["perfect"] else "chip_bad"))
            else:
                parts.append(("  ✓ said", "chip"))
            if r["tries"] > 1:
                parts.append((f"  · try {r['tries']}", "chip"))
            if res["hint"] and not res["skipped"]:
                parts.append(("  · hint", "chip"))
        parts.append(("\n", None))
        if res is not None and not res["skipped"] and self.feedback == "live" and res["ops"]:
            for kind, target, got, _ in res["ops"]:
                if kind == "ok":
                    parts.append((target, "ok"))
                elif kind == "soft":
                    parts.append((target, "soft"))
                elif kind == "missing":
                    parts.append((f"[{target}]", "missing"))
                elif kind == "sub":
                    parts += [(target, "sub"), (f" → {got}", "subheard")]
                else:
                    parts.append((f"+{got}", "extra"))
                parts.append((" ", None))
            parts += self.en_parts(r["en"])
            if not res["perfect"]:
                parts.append((f"\nheard: “{res['heard']}”", "heard"))
        elif res is not None and res["skipped"]:
            parts.append((r["target"], "hidden"))
            parts += self.en_parts(r["en"])
        elif r["hidden"]:
            parts.append(("(your line)", "hidden"))
        else:
            parts.append((r["cue"], "cue"))
        if res is not None and not res["skipped"] and not (
                self.feedback == "live" and res["ops"]):    # scores at the end
            parts += self.en_parts(r["en"])
        if r["hint"] and (res is None or r["state"] == "listening"):
            parts.append((f"\nHint: {r['hint']}", "hint"))
        return parts

    def en_parts(self, en, approx=False):
        """The English, small, under a line that has been said (≈: he reworded it)."""
        if not en or not self.v_en.get():
            return []
        return [("\n" + ("≈ " if approx else "") + en, "en")]

    def set_current(self, i):
        t = self.txt
        t.tag_remove("cur", "1.0", "end")
        self.current = i
        if i is None or not (0 <= i < len(self.rows)):
            self.l_counter.configure(text="")
            return
        t.tag_add("cur", f"s{i}", f"e{i}")
        t.see(f"e{i}")
        t.see(f"s{i}")
        mine = [j for j, r in enumerate(self.rows) if r["kind"] in ("me", "free")]
        upto = len([j for j in mine if j <= i])
        self.l_counter.configure(text=f"your line {max(upto, 1)} of {len(mine)}")

    # ---- status ------------------------------------------------------------------
    def set_status(self, state, text=None, who=None):
        colors = {"idle": C["muted"], "loading": C["muted"], "speaking": C["owen"],
                  "listening": C["listen"], "thinking": C["soft"], "paused": C["you"],
                  "waiting": C["you"], "done": C["ok"]}
        default = {
            "idle": "Ready when you are",
            "loading": "Loading…",
            "speaking": f"{who} is speaking…" if who and who != "line" else "Your line, read for you…",
            "listening": "Your turn: speak now",
            "thinking": "Checking…",
            "paused": "Paused",
            "waiting": "Retry, hear your line, or continue",
            "done": "Finished",
        }
        self.state = state
        self.dot.itemconfigure(self.dot_id, fill=colors.get(state, C["muted"]))
        self.l_status.configure(text=text or default.get(state, ""))
        if state != "listening":
            self.meter.coords(self.meter_bar, 0, 0, 0, 10)
        self.paused = state == "paused"
        self.btn["pause"].configure(text=("▶  Resume\nSpace" if self.paused else "⏸  Pause\nSpace"))

    # ---- events from the engine --------------------------------------------------
    def poll(self):
        if self.bus is not None:
            for _ in range(300):
                try:
                    kind, d = self.bus.events.get_nowait()
                except Exception:
                    break
                try:
                    getattr(self, "ev_" + kind, lambda **_: None)(**d)
                except Exception as e:
                    log_error(traceback.format_exc())
                    if not self._shown_poll_error:     # once, not once per event
                        self._shown_poll_error = True
                        self.ev_note(f"Display problem: {e} (details in gui.log)")
        self.root.after(40, self.poll)

    def ev_items(self, items, level, feedback, mode):
        self.feedback = feedback
        self.setup_rows(items)

    def ev_current(self, i):
        self.set_current(i)

    def ev_row(self, i, **upd):
        if not (0 <= i < len(self.rows)):
            return
        r = self.rows[i]
        if upd.get("heard_line"):
            return
        if "state" in upd:
            r["state"] = upd["state"]
            if upd["state"] == "listening" and r["result"] is not None:
                r["result"] = None          # a new try: show the cue again
        for key in ("result", "tries", "free"):
            if key in upd:
                r[key] = upd[key]
        if "hint" in upd:
            r["hint"] = upd["hint"]
        self.render_row(i)
        if i == self.current:
            self.txt.see(f"e{i}")

    def ev_status(self, state, text=None, who=None, row=None):
        self.set_status(state, text, who)

    def ev_level(self, value):
        if self.state != "listening":
            return
        v = min(1.0, (value / 0.12) ** 0.5) if value > 0 else 0.0
        self.meter.coords(self.meter_bar, 0, 0, int(170 * v), 10)

    def ev_note(self, text):
        self.l_note.configure(text=text)
        self.root.after(6000, lambda: self.l_note.configure(text="")
                        if self.l_note.cget("text") == text else None)

    def ev_reset(self):
        for r in self.rows:
            r.update(state="pending", result=None, tries=0, hint=None, free=None)
        self.render_all()

    def ev_summary(self, rows, totals):
        self.summary_rows = rows
        self.fill_review(rows, totals)
        if rows:
            self.root.after(900, lambda: self.nb.select(self.tab_review))

    def ev_error(self, text):
        log_error(text)
        lines = text.strip().splitlines() or ["Something went wrong."]
        messagebox.showerror("Spanish practice", lines[-1][:500])

    def ev_finished(self):
        self.controls_enabled(False)
        self.setup_enabled(True)
        self.set_current(None)
        self.set_status("done" if self.summary_rows else "idle")

    # ---- review ------------------------------------------------------------------
    def fill_review(self, rows, totals):
        self.rtree.delete(*self.rtree.get_children())
        if not rows:
            self.l_rev_big.configure(text="No lines scored.")
            self.l_rev_small.configure(text="")
            return
        n = totals["lines"]
        self.l_rev_big.configure(text=f"{totals['first_perfect']}/{n} perfect on the first try"
                                      f"   ·   {totals['final_perfect']}/{n} by the end")
        bits = [f"first-try average {totals['first_avg']:.0%}",
                f"hints {totals['hints']}", f"skipped {totals['skipped']}",
                f"avg pause before speaking {totals['hes']:.1f}s",
                f"{totals['wpm']:.0f} words/min"]
        if totals["off_script"]:
            bits.append("partner off-script on lines " + ", ".join(map(str, totals["off_script"])))
        self.l_rev_small.configure(text="  ·  ".join(bits))
        for k, r in enumerate(rows):
            tag = "good" if r["first"] >= 0.999 else ("fixed" if r["final"] >= 0.999 else "bad")
            self.rtree.insert("", "end", iid=str(k), tags=(tag,), values=(
                r["n"], "skipped" if r["attempts"][0]["skipped"] else f"{r['first']:.0%}",
                "skipped" if r["skipped"] else f"{r['final']:.0%}", r["tries"],
                "yes" if r["hint"] else "", r["text"]))
        bad = [str(k) for k, r in enumerate(rows) if r["first"] < 0.999]
        if bad:
            self.rtree.selection_set(bad[0])
        self.show_detail()

    def show_detail(self):
        d = self.detail
        d.configure(state="normal")
        d.delete("1.0", "end")
        sel = self.rtree.selection()
        if sel:
            r = self.summary_rows[int(sel[0])]
            d.insert("end", f"Line {r['n']}:  {r['text']}\n", "meta")
            for k, a in enumerate(r["attempts"], 1):
                if a["skipped"]:
                    d.insert("end", f"\nTry {k}: skipped\n", "chip_bad")
                    continue
                d.insert("end", f"\nTry {k}: {'✓' if a['perfect'] else '✗'} {a['accuracy']:.0%}"
                                f"{'  (hint)' if a['hint'] else ''}\n",
                         "chip_ok" if a["perfect"] else "chip_bad")
                for kind, target, got, _ in a["ops"]:
                    if kind == "ok":
                        d.insert("end", target, "ok")
                    elif kind == "soft":
                        d.insert("end", target, "soft")
                    elif kind == "missing":
                        d.insert("end", f"[{target}]", "missing")
                    elif kind == "sub":
                        d.insert("end", target, "sub")
                        d.insert("end", f" → {got}", "subheard")
                    else:
                        d.insert("end", f"+{got}", "extra")
                    d.insert("end", " ")
                d.insert("end", f"\nheard: “{a['heard']}”\n", "heard")
        else:
            d.insert("end", "Select a line to see each try.", "meta")
        d.configure(state="disabled")

    def practice_selected(self):
        sel = self.rtree.selection()
        lines = [(self.summary_rows[int(s)]["slug"], self.summary_rows[int(s)]["n"]) for s in sel]
        if not lines:
            messagebox.showinfo("Spanish practice", "Select one or more lines first.")
            return
        self.start("lines", lines)

    def practice_missed(self):
        lines = [(r["slug"], r["n"]) for r in self.summary_rows if r["first"] < 0.999]
        if not lines:
            messagebox.showinfo("Spanish practice", "Nothing missed. ¡Muy bien!")
            return
        self.start("lines", lines)

    # ---- progress ----------------------------------------------------------------
    def refresh_progress(self):
        from db import DB
        try:
            db = DB(self.opts.db) if self.opts.db else DB()
            rows = db.stats(None)
            weak = len(db.weak_lines(limit=1000))
        except Exception as e:
            self.l_prog.configure(text=f"Could not read progress: {e}")
            return
        self.ptree.delete(*self.ptree.get_children())
        texts, now = {}, time.time()
        for r in rows:
            if r["script"] not in texts:
                try:
                    texts[r["script"]] = {t["n"]: t["text"]
                                          for t in study.load_script(r["script"])["turns"]}
                except Exception:
                    texts[r["script"]] = {}
            due = r["due"]
            if due is None or due <= now:
                due_s = "now"
            else:
                days = (due - now) / 86400
                due_s = f"{days:.0f}d" if days >= 0.95 else f"{days * 24:.0f}h"
            last = r["last_accuracy"] or 0
            self.ptree.insert("", "end", tags=("good" if last >= 0.999 else "bad",), values=(
                r["script"], r["turn_n"], r["attempts"], f"{r['avg_accuracy']:.0%}",
                f"{last:.0%}", r["hints"] or 0, f"{r['avg_hesitation'] or 0:.1f}",
                f"{r['avg_wpm'] or 0:.0f}", due_s, texts[r["script"]].get(r["turn_n"], "")))
        self.l_prog.configure(text=(f"{len(rows)} lines practiced  ·  {weak} to review now"
                                    if rows else "No practice yet."))

    # ---- running -----------------------------------------------------------------
    def current_settings(self) -> dict:
        s = {
            "script": self.scripts.get(self.v_script.get(), DEFAULTS["script"]),
            "role": self.v_role.get(), "level": self.v_level.get(),
            "deviate": int(self.v_dev.get()), "pause_auto": self.v_pause_auto.get(),
            "pause": round(self.v_pause.get(), 1), "hint_never": self.v_hint_never.get(),
            "hint_after": round(self.v_hint.get()), "leniency": self.v_len.get(),
            "feedback": self.v_feedback.get(), "stop_on_mistake": self.v_stop.get(),
            "show_partner": self.v_show.get(), "show_en": self.v_en.get(),
            "speed": round(self.v_speed.get() * 20) / 20,
            "device": next((d[1] for d in self.devices if d[0] == self.v_mic.get()), ""),
            "from": self.v_from.get().strip(), "to": self.v_to.get().strip(),
        }
        self.settings = s
        try:
            SETTINGS.write_text(json.dumps(s, indent=2), encoding="utf-8")
        except OSError:
            pass
        return s

    def running(self):
        return bool(self.worker and self.worker.is_alive())

    def start(self, mode, lines=None):
        if self.running():
            return
        s = self.current_settings()
        sim = None
        if self.opts.sim:
            sim = json.loads(Path(self.opts.sim).read_text(encoding="utf-8"))
        try:
            cfg = config_from_settings(s, mode, db=self.opts.db, sim=sim, lines=lines)
        except ValueError as e:
            messagebox.showwarning("Spanish practice", str(e))
            return
        self.nb.select(self.tab_conv)
        self.rows = []
        self.summary_rows = []
        self.txt.configure(state="normal")
        self.txt.delete("1.0", "end")
        self.txt.configure(state="disabled")
        self.l_note.configure(text="")
        if s["device"] and cfg.device is None and sim is None:
            self.ev_note(f"Microphone \u201c{s['device']}\u201d is not connected: "
                         "using the default microphone.")
        self.bus = Bus()
        engine = self.engine = Engine(cfg, self.bus)
        self.setup_enabled(False)
        self.controls_enabled(True)
        self.set_status("loading")
        self.worker = threading.Thread(target=engine.run, daemon=True)
        self.worker.start()
        self.txt.focus_set()

    def send(self, cmd):
        if not self.running():
            return
        if cmd == "pause" and self.paused:
            cmd = "resume"
        self.bus.send(cmd)
        self.txt.focus_set()   # keys keep working after a click
        if cmd == "stop":
            self.set_status("loading", "Stopping…")

    def controls_enabled(self, on):
        for b in self.btn.values():
            b.state(["!disabled"] if on else ["disabled"])

    def setup_enabled(self, on):
        for b in (self.b_start, self.b_weak, self.b_drill, self.b_rev_sel,
                  self.b_rev_miss, self.b_rev_again):
            b.state(["!disabled"] if on else ["disabled"])

    def on_close(self):
        self.current_settings()
        if self.running():
            self.bus.send("stop")
            self.worker.join(timeout=2)
        self.root.destroy()


def log_error(text: str) -> None:
    """Append to gui.log (never raises: logging must not become the error)."""
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text.rstrip("\n") + "\n")
    except Exception:
        pass


def no_console_streams():
    """pythonw (the Desktop shortcut) has no console: sys.stdout/stderr are None,
    and anything that prints (print, warnings, logging, tqdm download bars)
    would crash. Send them to gui.log, or nowhere if it cannot be opened."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    # Hugging Face download progress bars (first-run Whisper model) are noise in a log
    os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
    try:
        log = open(LOG, "a", encoding="utf-8", buffering=1)
    except OSError:
        log = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = log
    if sys.stderr is None:
        sys.stderr = log


def work_area(root) -> tuple[int, int, int, int]:
    """(x, y, width, height) of the screen minus the taskbar (Windows), else
    the whole screen."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            r = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0):
                return r.left, r.top, r.right - r.left, r.bottom - r.top   # SPI_GETWORKAREA
        except Exception:
            pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight()


def fit_window(area, px: float) -> tuple[int, int, int, int, int, int]:
    """(width, height, x, y, min width, min height) for a work area (x, y,
    width, height) at a display scaling (1.0 = 100 %): the designed size, cut
    to fit the work area (a 1366x768 laptop has ~728 px above the taskbar) with
    room for the title bar, which is outside the geometry; centered."""
    x0, y0, ww, wh = area
    S = lambda n: int(round(n * px))           # noqa: E731
    frame = S(40)
    w = max(1, min(S(1260), ww - S(16)))
    h = max(1, min(S(840), wh - frame))
    return (w, h, x0 + max(0, (ww - w) // 2), y0 + max(0, (wh - h - frame) // 2),
            min(S(1060), w), min(S(680), h))


def windows_setup():
    """Before the window opens: sharp text at 125 % / 150 % display scaling, and
    the taskbar shows this app's icon instead of Python's."""
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)      # Windows 8.1+
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SpanishOral.Practice")
    except Exception:
        pass


def show_fatal(text: str) -> None:
    """The window could not open: say so in a dialog (pythonw has no console)."""
    try:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror("Spanish Practice", f"Spanish Practice could not start:\n{text}"
                                                 f"\n\nDetails are in {LOG}.", parent=root)
        root.destroy()
    except Exception:
        pass


def selftest(out: str) -> int:
    """Installed-app check used by the build: the bundled voice and speech
    models work, the scripts load and a Tk window opens. Writes JSON to out."""
    result = {"ok": False, "scripts_dir": str(study.SCRIPTS)}
    try:
        import tempfile
        from asr import ASR
        from audio import TTS, to16k
        result["scripts"] = study.list_slugs()
        line = study.load_script(result["scripts"][0])["turns"][0]["text"]
        audio, sr = TTS(cache_dir=Path(tempfile.mkdtemp())).synth(line, study.PARTNER_VOICE)
        heard = ASR("small", prompt=study.NAMES_PROMPT).transcribe(to16k(audio, sr))
        root = tk.Tk()
        root.withdraw()
        root.update()
        root.destroy()
        result.update(line=line, heard=heard, ok=bool(heard.strip()))
    except Exception:
        result["error"] = traceback.format_exc()
    Path(out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if result["ok"] else 1


def main():
    if FROZEN:
        DATA.mkdir(parents=True, exist_ok=True)
    no_console_streams()
    ap = argparse.ArgumentParser(description="Spanish oral practice window")
    ap.add_argument("--db", default=None)
    ap.add_argument("--sim", help="simulated mic plan (testing)")
    ap.add_argument("--autostart", action="store_true")
    ap.add_argument("--selftest", metavar="OUT.json", help=argparse.SUPPRESS)
    opts = ap.parse_args()
    if FROZEN:
        import latest_scripts
        log_error(latest_scripts.update(DATA))
        latest_scripts.use(DATA, study)
        if opts.db is None:
            opts.db = str(DATA / "progress.db")
    if opts.selftest:
        sys.exit(selftest(opts.selftest))
    if sys.platform == "win32":
        windows_setup()
    root = tk.Tk()
    PracticeWindow(root, opts)
    root.mainloop()
    # The window and its root refer to each other, so only the garbage collector
    # frees them. Do it now, on this (the main) thread: if the conversation
    # thread (still loading a model after a close) did it, Tcl would abort the
    # process ("Tcl_AsyncDelete: async handler deleted by the wrong thread").
    del root
    gc.collect()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log_error(traceback.format_exc())
        show_fatal(str(e) or type(e).__name__)
        raise
