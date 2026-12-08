"""Tests for audio.py and asr.py. No speech required, nothing is played aloud.

Run: .venv\\Scripts\\python.exe -m unittest discover -s tests -p "test_audio.py"
(Mac: .venv/bin/python ...). Tests that need the Kokoro voice files skip if
models/ is empty; setup downloads them.
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import audio  # noqa: E402
from audio import (CHUNK, SR, Listener, SimSource, StreamingVAD, TTS,  # noqa: E402
                   load_wav, to16k)
from asr import ASR  # noqa: E402

LINE_A = "Voy al campo en Maine con mi familia."
LINE_B = "Cuesta cien dólares."

needs_models = unittest.skipIf(
    audio.missing_models(),
    f"Kokoro voice models not found in {audio.MODELS} (run setup first)")


class Shared:
    tts = None
    vad = None
    utt_a = None  # utterance from case (a), reused by the ASR test

    @classmethod
    def get(cls):
        if cls.tts is None:
            cls.tts = TTS()          # real cache dir: sim audio is reused across runs
            cls.vad = StreamingVAD()
        return cls


class TestTTS(unittest.TestCase):
    @needs_models
    def test_cached_generates_once(self):
        with tempfile.TemporaryDirectory() as d:
            t = TTS(cache_dir=Path(d))
            t._k = Shared.get().tts._kokoro()   # reuse the loaded model
            p1 = t.cached("Hola, ¿qué tal?", "em_alex")
            self.assertEqual(t.generated, 1)
            p2 = t.cached("Hola, ¿qué tal?", "em_alex")
            self.assertEqual(p1, p2)
            self.assertEqual(t.generated, 1)    # no regeneration
            a, sr = load_wav(p1)
            self.assertEqual(sr, 24000)
            self.assertGreater(len(a), sr // 4)
            t.cached("Hola, ¿qué tal?", "em_alex", speed=0.8)
            self.assertEqual(t.generated, 2)    # speed is part of the key

    def test_to16k_length(self):
        x = np.random.default_rng(0).standard_normal(24000).astype(np.float32)
        y = to16k(x, 24000)
        self.assertEqual(y.dtype, np.float32)
        self.assertEqual(len(y), 16000)
        self.assertEqual(len(to16k(x[:16000], 16000)), 16000)

    def test_play_disabled_is_noop(self):
        audio.play(np.zeros(10, dtype=np.float32), 16000, enabled=False)


class TestModelsMissing(unittest.TestCase):
    def test_clear_message_instead_of_a_traceback(self):
        with tempfile.TemporaryDirectory() as d:
            t = TTS(models_dir=Path(d), cache_dir=Path(d))
            with self.assertRaises(audio.ModelsMissing) as cm:
                t.cached("Hola.", "em_alex")
            msg = str(cm.exception)
            self.assertIsInstance(cm.exception, audio.UserError)
            self.assertIn("kokoro-v1.0.onnx", msg)
            self.assertIn("voices-v1.0.bin", msg)
            self.assertIn(d, msg)
            self.assertEqual(len(msg.splitlines()), 1)     # the window shows the last line

    def test_message_names_this_platforms_setup(self):
        self.assertIn("setup_windows.cmd", audio.models_missing_msg(platform="win32"))
        self.assertIn("./setup_mac.sh", audio.models_missing_msg(platform="darwin"))

    def test_models_only_from_env_or_repo(self):
        with mock.patch.dict(os.environ, {"KOKORO_MODELS": "elsewhere"}):
            self.assertEqual(audio._models_dir(), Path("elsewhere"))
        with mock.patch.dict(os.environ):
            os.environ.pop("KOKORO_MODELS", None)
            self.assertEqual(audio._models_dir(), audio.PROJECT / "models")


@needs_models
class TestVAD(unittest.TestCase):
    def _probs(self, x):
        v = Shared.get().vad
        v.reset()
        n = len(x) // CHUNK * CHUNK
        return np.array([v.process(c) for c in x[:n].reshape(-1, CHUNK)])

    def test_speech_vs_silence(self):
        s = Shared.get()
        a, sr = load_wav(s.tts.cached(LINE_A, "em_alex"))
        speech = self._probs(to16k(a, sr))
        self.assertGreater(speech.max(), 0.9)
        self.assertGreater((speech >= 0.5).mean(), 0.4)
        silent = self._probs(np.zeros(SR * 2, dtype=np.float32))
        self.assertLess(silent.max(), 0.2)


@needs_models
class TestListener(unittest.TestCase):
    def _listen(self, item, **kw):
        s = Shared.get()
        src = SimSource([item], tts=s.tts)
        calls = []
        utt = Listener(src, vad=s.vad, **kw).listen(on_stall=lambda: calls.append(1))
        return utt, len(calls)

    def test_a_normal_turn(self):
        utt, stalls = self._listen([("silence", 0.5), ("text", LINE_A), ("silence", 3)])
        self.assertIsNotNone(utt)
        self.assertAlmostEqual(utt.hesitation, 0.5, delta=0.3)
        self.assertFalse(utt.stalled)
        self.assertEqual(stalls, 0)
        a, sr = load_wav(Shared.tts.cached(LINE_A, audio.SIM_VOICE))
        speech_len = len(a) / sr
        self.assertGreater(utt.duration, 0.6 * speech_len)
        self.assertLessEqual(utt.duration, speech_len + 0.2)
        # Ended via 1.5 s of silence, not the 3 s of input: audio is trimmed
        # to the speech plus short pre-roll / tail.
        self.assertLess(len(utt.audio) / SR, speech_len + 0.8)
        Shared.utt_a = utt

    def test_b_stall_then_answer(self):
        utt, stalls = self._listen([("silence", 5), ("text", LINE_B), ("silence", 3)])
        self.assertEqual(stalls, 1)
        self.assertIsNotNone(utt)
        self.assertTrue(utt.stalled)
        self.assertAlmostEqual(utt.hesitation, 5.0, delta=0.3)

    def test_b2_no_stall_once_speech_started(self):
        # speech starting at ~3.94 s (onset confirmed after the 4 s stall time) must not trigger a hint
        utt, stalls = self._listen([("silence", 3.86), ("text", LINE_B), ("silence", 3)])
        self.assertEqual(stalls, 0)
        self.assertIsNotNone(utt)
        self.assertFalse(utt.stalled)

    def test_c_nothing_said(self):
        utt, stalls = self._listen([("silence", 30)])
        self.assertIsNone(utt)
        self.assertEqual(stalls, 1)

    def test_next_item(self):
        s = Shared.get()
        src = SimSource([[("silence", 30)], [("silence", 0.3), ("text", LINE_B)]], tts=s.tts)
        lis = Listener(src, vad=s.vad, max_wait=2.0)
        self.assertIsNone(lis.listen())
        src.next_item()
        self.assertIsNotNone(lis.listen())


class TestASR(unittest.TestCase):
    @needs_models
    def test_d_transcribe_utterance(self):
        if Shared.utt_a is None:
            TestListener("test_a_normal_turn").test_a_normal_turn()
        text = ASR().transcribe(Shared.utt_a.audio).lower()
        print("\n  ASR heard:", text.encode("ascii", "replace").decode())
        self.assertIn("campo", text)
        self.assertIn("familia", text)

    def test_short_audio_empty(self):
        self.assertEqual(ASR().transcribe(np.zeros(1000, dtype=np.float32)), "")


class TestASRLoad(unittest.TestCase):
    """Which way the Whisper model is loaded (faster-whisper faked: no network,
    no model)."""

    def load(self, local, fail=None):
        import faster_whisper
        calls = []

        def fake(size, **kw):
            calls.append(kw)
            if fail is not None:
                raise fail
            return "model"
        with mock.patch.object(ASR, "local_path", lambda self: local), \
                mock.patch.object(faster_whisper, "WhisperModel", fake):
            return ASR("small")._load(), calls

    def test_downloaded_model_loads_without_the_network(self):
        model, calls = self.load(local="/somewhere/faster-whisper-small")
        self.assertEqual(model, "model")
        self.assertEqual(len(calls), 1)
        self.assertIs(calls[0].get("local_files_only"), True)

    def test_first_run_downloads_it(self):
        model, calls = self.load(local=None)
        self.assertEqual(model, "model")
        self.assertFalse(calls[0].get("local_files_only", False))

    def test_failed_download_says_what_to_do(self):
        with self.assertRaises(audio.UserError) as cm:
            self.load(local=None, fail=OSError("Connection refused"))
        lines = str(cm.exception).splitlines()
        self.assertIn("Connection refused", lines[0])                 # for the log
        self.assertIn("Connect to the internet", lines[-1])           # what the window shows

    def test_half_downloaded_model_is_not_cached(self):
        from faster_whisper import utils
        with tempfile.TemporaryDirectory() as d:
            Path(d, "config.json").write_text("{}", encoding="utf-8")
            with mock.patch.object(utils, "download_model", lambda *a, **k: d):
                self.assertFalse(ASR("small").cached())        # model.bin still missing
                for f in ("model.bin", "tokenizer.json"):
                    Path(d, f).write_bytes(b"x")
                self.assertEqual(ASR("small").local_path(), d)
                self.assertTrue(ASR("small").cached())

    def test_not_downloaded_is_not_cached(self):
        from faster_whisper import utils

        def missing(*a, **k):
            raise FileNotFoundError("not in the cache")
        with mock.patch.object(utils, "download_model", missing):
            self.assertFalse(ASR("small").cached())


class TestMic(unittest.TestCase):
    def test_open_close_default_input(self):
        try:
            import sounddevice as sd
            sd.query_devices(kind="input")
        except Exception as e:  # no device / no PortAudio
            self.skipTest(f"no input device: {e}")
        import time
        try:
            with audio.MicSource() as mic:
                time.sleep(0.5)
                mic.mute()
                mic.flush()
                mic.unmute()
                time.sleep(0.1)
                got = mic.q.qsize()
        except Exception as e:
            self.skipTest(f"could not open input device: {e}")
        self.assertGreaterEqual(got, 0)


class TestMicChecks(unittest.TestCase):
    """Blocked / vanished mic, fed through the callback (no device opened)."""

    def feed(self, mic, block, seconds):
        for _ in range(int(seconds * SR / CHUNK)):
            mic._callback(block.reshape(-1, 1), CHUNK, None, None)

    def test_all_zero_audio_means_blocked(self):
        mic = audio.MicSource()
        self.feed(mic, np.zeros(CHUNK, dtype=np.float32), audio.BLOCKED_AFTER + 0.2)
        self.assertTrue(mic.blocked)
        with self.assertRaises(audio.MicError) as cm:
            for _ in mic.chunks():
                pass
        self.assertEqual(str(cm.exception), audio.BLOCKED_MSG)

    def test_real_noise_is_not_blocked(self):
        mic = audio.MicSource()
        noise = np.random.default_rng(0).normal(0, 1e-4, CHUNK).astype(np.float32)
        self.feed(mic, noise, 0.1)
        self.feed(mic, np.zeros(CHUNK, dtype=np.float32), audio.BLOCKED_AFTER + 1)
        self.assertFalse(mic.blocked)
        n = sum(1 for _, __ in zip(range(10), mic.chunks()))
        self.assertEqual(n, 10)

    def test_muted_audio_does_not_count(self):
        mic = audio.MicSource()
        mic.mute()
        self.feed(mic, np.zeros(CHUNK, dtype=np.float32), audio.BLOCKED_AFTER + 1)
        self.assertFalse(mic.blocked)

    def test_no_audio_at_all_raises_instead_of_hanging(self):
        mic = audio.MicSource()
        old = audio.STALL_AFTER
        audio.STALL_AFTER = 0.2
        try:
            with self.assertRaises(audio.MicError):
                next(mic.chunks())
        finally:
            audio.STALL_AFTER = old

    def test_windows_mic_that_never_sends_anything_is_blocked(self):
        with mock.patch.object(audio, "WINDOWS", True), \
                mock.patch.object(audio, "STALL_AFTER", 0.2):
            mic = audio.MicSource()
            with self.assertRaises(audio.MicError) as cm:
                next(mic.chunks())
            self.assertEqual(str(cm.exception), audio.BLOCKED_MSG)
            mic = audio.MicSource()               # it sent audio, then stopped: unplugged
            self.feed(mic, np.full(CHUNK, 1e-3, dtype=np.float32), 0.1)
            mic.flush()
            with self.assertRaises(audio.MicError) as cm:
                next(mic.chunks())
            self.assertEqual(str(cm.exception), audio.STALLED_MSG)


class TestMicOpen(unittest.TestCase):
    """Opening the mic fails (Windows privacy block: PortAudio error -9999)."""

    def setUp(self):
        try:
            import sounddevice as sd
        except Exception as e:      # no PortAudio on this machine
            self.skipTest(f"sounddevice not available: {e}")
        self.sd = sd
        self.err = sd.PortAudioError(
            "Error opening InputStream: Unanticipated host error", -9999)

    def test_windows_open_failure_says_how_to_unblock(self):
        with mock.patch.object(audio, "WINDOWS", True), \
                mock.patch.object(self.sd, "InputStream", side_effect=self.err):
            with self.assertRaises(audio.MicError) as cm:
                with audio.MicSource():
                    pass
        lines = str(cm.exception).splitlines()
        self.assertEqual(lines[-1], audio.BLOCKED_MSG)        # what the window shows
        self.assertIn("Unanticipated host error", lines[0])   # what gui.log gets

    def test_mac_open_failure_unchanged(self):
        with mock.patch.object(audio, "WINDOWS", False), \
                mock.patch.object(self.sd, "InputStream", side_effect=self.err):
            with self.assertRaises(self.sd.PortAudioError):
                with audio.MicSource():
                    pass

    def test_close_error_never_hides_the_session_error(self):
        mic = audio.MicSource()
        mic.stream = mock.Mock(**{"stop.side_effect": self.err})
        self.assertFalse(mic.__exit__(ValueError, ValueError("x"), None))
        self.assertIsNone(mic.stream)


class TestMessages(unittest.TestCase):
    def test_windows_blocked_message_names_the_switches(self):
        msg = audio.blocked_msg("win32")
        for want in ("Settings > Privacy & security > Microphone", '"Microphone access"',
                     '"Let desktop apps access your microphone"',
                     "close and reopen Spanish Practice"):
            self.assertIn(want, msg)
        self.assertEqual(len(msg.splitlines()), 1)

    def test_mac_blocked_message_kept(self):
        self.assertEqual(audio.blocked_msg("darwin"),
                         "macOS is blocking the microphone. Open System Settings > Privacy & "
                         "Security > Microphone, turn on Spanish Practice (or Terminal, if you "
                         "started it from Terminal), then quit and reopen it.")


if __name__ == "__main__":
    unittest.main()
