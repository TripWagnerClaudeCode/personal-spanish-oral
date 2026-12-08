"""The window: settings -> engine config, microphone choice (with fake Windows
and Mac device lists), and a full simulated conversation driven through the
real Tk window (no mic, no sound)."""
import gc
import json
import os
import sys
import tempfile
import time
import unittest
import warnings
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import audio  # noqa: E402
import gui  # noqa: E402

A1 = "¡Hola, Owen! ¿Qué tal?"
A3 = "Regular, tengo mucho sueño. ¡Necesito ir de vacaciones!"
A3_BAD = "Regular, tengo sueño. ¡Necesito ir de vacaciones!"
A5 = "¡Qué bien! ¿Fuiste a Francia el año pasado?"

needs_models = unittest.skipIf(
    audio.missing_models(),
    f"Kokoro voice models not found in {audio.MODELS} (run setup first)")


def setUpModule():
    # The window reads and writes gui_settings.json (and gui.log) next to
    # gui.py. Give the tests their own: your choices (another script, Exam
    # level, English hidden) must not change what they check, and they must
    # never overwrite your settings.
    tmp = Path(tempfile.mkdtemp())
    for name, path in (("SETTINGS", tmp / "gui_settings.json"), ("LOG", tmp / "gui.log")):
        patch = mock.patch.object(gui, name, path)
        patch.start()
        unittest.addModuleCleanup(patch.stop)


def say(t):
    return [["silence", 0.5], ["text", t], ["silence", 2.0]]


def tk_root(test):
    """A hidden Tk root, or skip the test where there is no display."""
    import tkinter as tk
    try:
        root = tk.Tk()
    except tk.TclError as e:
        test.skipTest(f"no display for Tk: {e}")
    root.withdraw()
    # A window and its root refer to each other, so only the garbage collector
    # frees them. Do it here, on the main thread: if a later test's engine
    # thread did it, Tcl would abort the whole run ("Tcl_AsyncDelete: async
    # handler deleted by the wrong thread").
    test.addCleanup(gc.collect)
    return root


class FakeSD:
    """Stands in for the sounddevice module: query_devices(), query_hostapis(),
    default.hostapi and check_input_settings() (16 kHz mono works for the
    indices in opens_16k)."""

    def __init__(self, apis, devices, default_api, opens_16k=None):
        self.apis = apis
        self.devices = devices
        self.default = type("Default", (), {"hostapi": default_api})()
        self.opens_16k = set(range(len(devices))) if opens_16k is None else set(opens_16k)

    def query_devices(self):
        return [dict(d, index=i) for i, d in enumerate(self.devices)]

    def query_hostapis(self, index=None):
        return tuple(self.apis) if index is None else self.apis[index]

    def check_input_settings(self, device=None, channels=None, dtype=None, samplerate=None):
        assert (channels, dtype, samplerate) == (1, "float32", 16000)
        if device not in self.opens_16k:
            raise RuntimeError("Invalid sample rate [PaErrorCode -9997]")


def dev(name, api, ins, outs):
    return {"name": name, "hostapi": api, "max_input_channels": ins,
            "max_output_channels": outs, "default_samplerate": 48000.0}


HEADSET = "Headset Microphone (USB Gaming Headset)"   # 39 characters: MME cuts it to 31
LAPTOP = "Microphone Array (Realtek(R) Audio)"


def windows_sd(opens_16k=None):
    """The same two mics under MME, DirectSound, WASAPI and WDM-KS, as
    sounddevice reports them on Windows 10/11."""
    devices = [
        dev("Microsoft Sound Mapper - Input", 0, 2, 0),        # 0  MME
        dev(HEADSET[:31], 0, 1, 0),                            # 1
        dev(LAPTOP[:31], 0, 2, 0),                             # 2
        dev("Microsoft Sound Mapper - Output", 0, 0, 2),       # 3
        dev("Headphones (USB Gaming Headset)", 0, 0, 2),       # 4
        dev("Speakers (Realtek(R) Audio)", 0, 0, 2),           # 5
        dev("Primary Sound Capture Driver", 1, 2, 0),          # 6  DirectSound
        dev(HEADSET, 1, 1, 0),                                 # 7
        dev(LAPTOP, 1, 2, 0),                                  # 8
        dev("Primary Sound Driver", 1, 0, 2),                  # 9
        dev("Headphones (USB Gaming Headset)", 1, 0, 2),       # 10
        dev("Speakers (Realtek(R) Audio)", 1, 0, 2),           # 11
        dev("Headphones (USB Gaming Headset)", 2, 0, 2),       # 12 WASAPI
        dev(HEADSET, 2, 1, 0),                                 # 13
        dev(LAPTOP, 2, 2, 0),                                  # 14
        dev("Speakers (Realtek(R) Audio)", 2, 0, 2),           # 15
        dev("Microphone Array 1 (Realtek HD Audio Mic input)", 3, 2, 0),   # 16 WDM-KS
        dev("Headset Microphone (USB Gaming Headset)", 3, 1, 0),           # 17
    ]
    apis = [
        {"name": "MME", "devices": [0, 1, 2, 3, 4, 5],
         "default_input_device": 2, "default_output_device": 5},
        {"name": "Windows DirectSound", "devices": [6, 7, 8, 9, 10, 11],
         "default_input_device": 8, "default_output_device": 11},
        {"name": "Windows WASAPI", "devices": [12, 13, 14, 15],
         "default_input_device": 14, "default_output_device": 15},
        {"name": "Windows WDM-KS", "devices": [16, 17],
         "default_input_device": -1, "default_output_device": -1},
    ]
    # WASAPI (shared) and WDM-KS entries cannot open at 16 kHz without resampling
    return FakeSD(apis, devices, 0, opens_16k if opens_16k is not None
                  else [0, 1, 2, 6, 7, 8])


def mac_sd():
    devices = [
        dev("MacBook Pro Microphone", 0, 1, 0),
        dev("MacBook Pro Speakers", 0, 0, 2),
        dev("USB Audio Device", 0, 1, 2),
        dev("Aggregate Device", 0, 0, 0),
    ]
    apis = [{"name": "Core Audio", "devices": [0, 1, 2, 3],
             "default_input_device": 0, "default_output_device": 1}]
    return FakeSD(apis, devices, 0)


class TestSettings(unittest.TestCase):
    def test_settings_to_config(self):
        s = dict(gui.DEFAULTS, level="exam", deviate=35, pause_auto=False, pause=3.5,
                 hint_never=True, leniency="balanced", feedback="end",
                 stop_on_mistake=True, **{"from": "5", "to": "9"})
        c = gui.config_from_settings(s, "script", db="x.db")
        self.assertEqual((c.level, c.deviate, c.pause, c.hint_after, c.leniency),
                         ("exam", 0.35, 3.5, 0.0, "balanced"))
        self.assertEqual((c.start, c.end, c.feedback, c.stop_on_mistake, c.audio),
                         (5, 9, "end", True, True))
        c = gui.config_from_settings(dict(gui.DEFAULTS), "lines", lines=[("las-vacaciones", 3)])
        self.assertEqual((c.mode, c.lines, c.start, c.pause, c.hint_after),
                         ("lines", [("las-vacaciones", 3)], None, None, 4.0))
        with self.assertRaises(ValueError):
            gui.config_from_settings(dict(gui.DEFAULTS, **{"from": "abc"}), "script")

    def test_microphone_saved_by_name(self):
        """This computer's real devices (none on a CI runner: nothing to loop over)."""
        self.assertIsNone(gui.device_spec(""))
        self.assertIsNone(gui.device_spec("No Such Microphone 123"))   # gone -> default mic
        self.assertIsNone(gui.device_spec("3,1"))      # old index format -> default mic
        for label, name in gui.input_devices()[1:]:
            self.assertEqual(label, name)
            spec = gui.device_spec(name)
            self.assertRegex(spec, r"^\d+,-?\d+$")

    def test_saved_settings_ignore_unknown_keys(self):
        tmp = Path(tempfile.mkdtemp(), "gui_settings.json")     # never your own settings
        tmp.write_text(json.dumps({"level": "blank", "loop": True}), encoding="utf-8")
        with mock.patch.object(gui, "SETTINGS", tmp):
            s = gui.load_settings()
        self.assertEqual(s["level"], "blank")
        self.assertNotIn("loop", s)


class TestMicrophones(unittest.TestCase):
    """Microphone list and saved-name lookup on fake device lists."""

    def test_windows_lists_each_mic_once_by_full_name(self):
        got = gui.input_devices(windows_sd())
        # MME only (the default host API), no Sound Mapper, full names from DirectSound
        self.assertEqual(got, [("Default microphone", ""), (HEADSET, HEADSET), (LAPTOP, LAPTOP)])

    def test_windows_saved_name_resolves_to_mme_at_16k(self):
        sd = windows_sd()
        self.assertEqual(gui.device_spec(HEADSET, sd), "1,5")         # MME in, MME default out
        self.assertEqual(gui.device_spec(HEADSET[:31], sd), "1,5")    # name saved cut short
        self.assertEqual(gui.device_spec(LAPTOP, sd), "2,5")
        self.assertIsNone(gui.device_spec("Microphone (Webcam)", sd))  # not connected
        self.assertIsNone(gui.device_spec("", sd))

    def test_windows_falls_back_to_an_entry_that_opens_at_16k(self):
        sd = windows_sd(opens_16k=[0, 2, 7, 8])        # the MME headset entry fails
        self.assertEqual(gui.device_spec(HEADSET, sd), "7,11")   # DirectSound in + out
        sd = windows_sd(opens_16k=[0, 2, 8])           # no entry of the headset opens
        self.assertIsNone(gui.device_spec(HEADSET, sd))
        self.assertEqual(gui.input_devices(sd), [("Default microphone", ""), (LAPTOP, LAPTOP)])

    def test_mac_list_and_lookup_unchanged(self):
        sd = mac_sd()
        self.assertEqual(gui.input_devices(sd), [
            ("Default microphone", ""),
            ("MacBook Pro Microphone", "MacBook Pro Microphone"),
            ("USB Audio Device", "USB Audio Device")])
        self.assertEqual(gui.device_spec("USB Audio Device", sd), "2,1")
        self.assertEqual(gui.device_spec("MacBook Pro Microphone", sd), "0,1")
        self.assertIsNone(gui.device_spec("MacBook Pro Speakers", sd))   # not an input

    def test_broken_audio_layer_means_default_mic(self):
        class Broken:
            def __getattr__(self, name):
                raise OSError("PortAudio library not found")
        self.assertEqual(gui.input_devices(Broken()), [("Default microphone", "")])
        self.assertIsNone(gui.device_spec("Anything", Broken()))

    def test_same_mic(self):
        self.assertTrue(gui.same_mic(HEADSET, HEADSET[:31]))
        self.assertTrue(gui.same_mic(HEADSET[:31], HEADSET))
        self.assertFalse(gui.same_mic(HEADSET, HEADSET[:30]))       # not MME's cut
        self.assertFalse(gui.same_mic("USB Mic", "USB Mic 2"))


class TestNoConsole(unittest.TestCase):
    def test_pythonw_output_goes_to_the_log(self):
        """pythonw: sys.stdout / sys.stderr are None. print, warnings and tqdm
        (Hugging Face download bars) must land in gui.log, not crash."""
        from tqdm import tqdm
        tmp = Path(tempfile.mkdtemp(), "gui.log")
        out, err = sys.stdout, sys.stderr
        env = os.environ.get("HF_HUB_DISABLE_PROGRESS_BARS")
        try:
            with mock.patch.object(gui, "LOG", tmp):
                sys.stdout, sys.stderr = None, None
                gui.no_console_streams()
                print("printed line")
                with warnings.catch_warnings():
                    warnings.simplefilter("always")
                    warnings.warn("a warning line")
                for _ in tqdm(range(3), file=None):
                    pass
                gui.log_error("logged error")
                sys.stdout.flush()
                log = sys.stdout
        finally:
            sys.stdout, sys.stderr = out, err
            if env is None:
                os.environ.pop("HF_HUB_DISABLE_PROGRESS_BARS", None)
            else:
                os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = env
        log.close()
        text = tmp.read_text(encoding="utf-8")
        for want in ("printed line", "a warning line", "logged error"):
            self.assertIn(want, text)

    def test_console_streams_left_alone(self):
        out, err = sys.stdout, sys.stderr
        gui.no_console_streams()
        self.assertIs(sys.stdout, out)
        self.assertIs(sys.stderr, err)


class TestWindowBits(unittest.TestCase):
    def window(self, root):
        opts = type("O", (), {"db": None, "sim": None, "autostart": False})()
        return gui.PracticeWindow(root, opts)

    def test_partner_named_for_each_role(self):
        root = tk_root(self)
        try:
            w = self.window(root)
            w.v_level.set("exam")
            w.v_role.set("A")
            w._labels()
            self.assertIn("Owen goes off-script", w.l_dev.cget("text"))
            self.assertIn("Owen", w.exam_info.cget("text"))
            w.v_role.set("B")
            w._labels()
            self.assertIn("Trip goes off-script", w.l_dev.cget("text"))
            self.assertIn("Trip may improvise", w.exam_info.cget("text"))
            self.assertIn("Recovery drill: Trip", w.l_modes.cget("text"))
        finally:
            root.destroy()

    def test_partner_speed_slider(self):
        """The partner's speed snaps to 0.05 steps, is saved, and reaches a
        conversation that is already running (from his next line)."""
        from conversation import Config
        root = tk_root(self)
        try:
            w = self.window(root)
            w.v_speed.set(0.83)
            w._labels()
            self.assertEqual(w.l_speed.cget("text"), "Speed: 0.85×  (slower)")
            w.engine = type("E", (), {"cfg": Config()})()
            w.worker = mock.Mock(**{"is_alive.return_value": True})    # a run is going
            w.v_speed.set(0.7)
            w._labels()
            self.assertEqual(w.engine.cfg.speed, 0.7)
            w.worker = None
            self.assertEqual(w.current_settings()["speed"], 0.7)
            self.assertEqual(gui.config_from_settings(w.settings, "script").speed, 0.7)
        finally:
            root.destroy()

    def test_scrolling_over_a_list_does_not_change_it(self):
        """Wheel or two-finger swipe over the Script / Microphone list or the
        line numbers scrolls the panel; it must not pick another script."""
        import tkinter as tk
        from tkinter import ttk
        root = tk_root(self)
        try:
            w = self.window(root)
            root.update()
            boxes, todo = [], list(root.winfo_children())
            while todo:
                x = todo.pop()
                todo.extend(x.winfo_children())
                if isinstance(x, (ttk.Combobox, ttk.Spinbox)):
                    boxes.append(x)
            self.assertGreaterEqual(len(boxes), 4)     # script, mic, from, to
            before = [b.get() for b in boxes]
            for b in boxes:
                for delta in (120, -120, 120):
                    b.event_generate("<MouseWheel>", delta=delta)
                if gui.TK9:     # Tk 9: trackpad (the class bindings act on every 12th / 15th)
                    for k in range(1, 4):
                        for dy in (5, -5):
                            b.event_generate("<TouchpadScroll>", delta=dy & 0xffff,
                                             serial=60 * k)
            root.update()
            self.assertEqual([b.get() for b in boxes], before)
            self.assertIn(w.v_script.get(), before)
        finally:
            root.destroy()

    def test_repeated_callback_errors_show_one_dialog(self):
        root = tk_root(self)
        tmp = Path(tempfile.mkdtemp(), "gui.log")
        try:
            w = self.window(root)

            def fail(msg):
                try:
                    raise RuntimeError(msg)
                except RuntimeError:
                    w._tk_error(*sys.exc_info())

            with mock.patch.object(gui, "LOG", tmp), \
                    mock.patch.object(gui.messagebox, "showerror",
                                      side_effect=lambda *a, **k: fail("while open")) as shown:
                for _ in range(5):
                    fail("every wheel step")         # the same error again and again
                self.assertEqual(shown.call_count, 1)      # nested "while open": logged only
                fail("another problem")
                self.assertEqual(shown.call_count, 2)
            log = tmp.read_text(encoding="utf-8")
            self.assertGreaterEqual(log.count("RuntimeError: every wheel step"), 5)  # all logged
            self.assertIn("RuntimeError: while open", log)
        finally:
            root.destroy()

    def test_window_is_freed_on_the_main_thread_when_closed(self):
        """After the window closes, main() frees it itself: left to the garbage
        collector, the conversation thread could free it and Tcl would abort."""
        import tkinter as tk
        import weakref
        tk_root(self).destroy()                  # (skips where there is no display)
        roots = []

        class ClosedAtOnce(tk.Tk):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                self.withdraw()

            def mainloop(self, n=0):
                roots.append(weakref.ref(self))
                self.destroy()

        with mock.patch.object(gui.tk, "Tk", ClosedAtOnce), \
                mock.patch.object(gui, "MAC", False), \
                mock.patch.object(gui, "windows_setup", lambda: None), \
                mock.patch.object(sys, "argv", ["gui.py"]):
            gc.disable()                         # only main() may collect it
            try:
                gui.main()
                self.assertIsNone(roots[0]())
            finally:
                gc.enable()

    def test_window_size_at_each_display_scaling(self):
        """Windows at 100 / 125 / 150 / 200 %: the window fits the work area
        (title bar included), never has a zero or negative size, and its
        minimum size is not bigger than the window. (Pure math: a Mac cannot
        show a window bigger than its own screen.)"""
        self.assertEqual(gui.fit_window((0, 0, 1920, 1032), 1.0)[:2], (1260, 840))  # as designed
        for px in (1.0, 1.25, 1.5, 2.0):
            for area in ((0, 0, 1366, 728), (0, 0, 1280, 680), (0, 0, 1920, 1032),
                         (0, 0, 2560, 1400), (-1920, 0, 1920, 1040), (0, 40, 1366, 728),
                         (0, 0, 20, 20)):
                with self.subTest(scaling=px, work_area=area):
                    w, h, x, y, mw, mh = gui.fit_window(area, px)
                    x0, y0, ww, wh = area
                    self.assertTrue(w > 0 and h > 0 and mw > 0 and mh > 0)
                    self.assertTrue(mw <= w and mh <= h)
                    if ww >= 200 and wh >= 200:            # a real screen
                        self.assertTrue(x0 <= x and x + w <= x0 + ww)
                        self.assertTrue(y0 <= y and y + h + round(40 * px) <= y0 + wh)

    def test_callback_error_is_logged_and_shown(self):
        root = tk_root(self)
        tmp = Path(tempfile.mkdtemp(), "gui.log")
        try:
            w = self.window(root)
            with mock.patch.object(gui, "LOG", tmp), \
                    mock.patch.object(gui.messagebox, "showerror") as shown:
                try:
                    raise ValueError("boom in a button")
                except ValueError:
                    w._tk_error(*sys.exc_info())
            self.assertIn("boom in a button", shown.call_args[0][1])
            self.assertIn("ValueError: boom in a button", tmp.read_text(encoding="utf-8"))
        finally:
            root.destroy()

    def test_window_fits_a_small_laptop_screen(self):
        root = tk_root(self)
        try:
            with mock.patch.object(gui, "work_area", return_value=(0, 0, 1366, 728)), \
                    mock.patch.object(gui, "MAC", False):
                w = self.window(root)
                root.update_idletasks()
                geo = root.geometry()
            size, x, y = geo.split("+")[0], int(geo.split("+")[1]), int(geo.split("+")[2])
            width, height = map(int, size.split("x"))
            self.assertLessEqual(x + width, 1366)
            self.assertLessEqual(y + height + w.S(40), 728)      # title bar included
        finally:
            root.destroy()


class TestTranslation(unittest.TestCase):
    def test_english_shows_only_after_a_line_is_said(self):
        root = tk_root(self)
        try:
            opts = type("O", (), {"db": None, "sim": None, "autostart": False})()
            w = gui.PracticeWindow(root, opts)
            base = {"who": "Owen", "off_script": False, "slug": "x"}
            w.setup_rows([
                dict(base, i=0, kind="partner", text="¡Hola, Trip!", n=2, en="Hi, Trip!"),
                dict(base, i=1, kind="me", who="You", text="", n=3, en="So-so, I'm sleepy.",
                     target="Regular.", cue="Regular.", hidden=False),
                dict(base, i=2, kind="partner", text="¡Qué bueno!", n=4, en="How nice!",
                     off_script=True),
            ])
            text = lambda: w.txt.get("1.0", "end")
            for en in ("Hi, Trip!", "So-so", "How nice!"):
                self.assertNotIn(en, text())                # nothing said yet
            w.ev_row(0, state="said")
            self.assertIn("Hi, Trip!", text())
            self.assertNotIn("So-so", text())
            w.ev_row(1, state="listening")
            self.assertNotIn("So-so", text())               # not while you are saying it
            att = {"heard": "regular", "accuracy": 1.0, "perfect": True,
                   "ops": [("ok", "Regular", "regular", None)], "hint": False, "skipped": False}
            w.ev_row(1, state="done", result=att, tries=1)
            self.assertIn("So-so, I'm sleepy.", text())
            w.ev_row(2, state="said")
            self.assertIn("≈ How nice!", text())             # he reworded it: the meaning
            w.v_en.set(False)
            w.render_all()
            self.assertNotIn("Hi, Trip!", text())
        finally:
            root.destroy()


@needs_models
class TestWindowRun(unittest.TestCase):
    def test_full_conversation_in_the_window(self):
        tmp = tempfile.mkdtemp()
        plan = Path(tmp, "plan.json")
        # A1 right, A3 wrong, then Back at A5 -> B2 again, A3 right, B4, A5 right
        plan.write_text(json.dumps({"listens": [say(A1), say(A3_BAD), {"cmd": "back"},
                                                say(A3), say(A5)]}, ensure_ascii=False),
                        encoding="utf-8")
        root = tk_root(self)
        try:
            opts = type("O", (), {"db": os.path.join(tmp, "w.db"), "sim": str(plan),
                                  "autostart": False})()
            w = gui.PracticeWindow(root, opts)
            w.v_from.set("1")
            w.v_to.set("5")
            w.v_role.set("A")
            w.start("script")
            deadline = time.time() + 240
            while (w.running() or not w.bus.events.empty()) and time.time() < deadline:
                root.update()
                time.sleep(0.02)
            for _ in range(20):
                root.update()
            text = w.txt.get("1.0", "end")
            self.assertIn("✓ 100%", text)
            self.assertIn("try 2", text)                   # line 3 was redone after Back
            self.assertIn("OWEN", text)                    # you are Trip: Owen is the partner
            self.assertEqual(len(w.summary_rows), 3)
            r3 = [r for r in w.summary_rows if r["n"] == 3][0]
            self.assertEqual((r3["tries"], r3["final"]), (2, 1.0))
            self.assertIn("1 by the end".replace("1", "3"), w.l_rev_big.cget("text"))
            self.assertEqual(w.state, "done")
            # every control has a button
            for cmd in ("back", "retry", "otra_vez", "skip", "continue", "hint", "hear",
                        "pause", "stop", "restart"):
                self.assertIn(cmd, w.btn)
            self.assertEqual(json.loads(gui.SETTINGS.read_text(encoding="utf-8"))["from"], "1")
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
