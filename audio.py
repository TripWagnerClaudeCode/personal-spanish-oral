"""Audio layer: Kokoro TTS (with a wav cache), playback, a streaming Silero VAD,
a real mic source, a deterministic simulated source, and a turn Listener.

Time inside Listener is counted in samples consumed, never wall-clock, so the
SimSource-driven tests run fast and give the same answer every time.
"""
from __future__ import annotations

import collections
import hashlib
import os
import queue
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf

PROJECT = Path(__file__).resolve().parent
WINDOWS = sys.platform == "win32"
MODEL_FILES = ("kokoro-v1.0.onnx", "voices-v1.0.bin")


class UserError(RuntimeError):
    """A problem the user can fix. The message says how; the window and the
    command line show it as is, without a traceback."""


class ModelsMissing(UserError):
    """The Kokoro voice model files are not where the app looks for them."""


def _models_dir() -> Path:
    """Kokoro model files: $KOKORO_MODELS if set, else this project's models/
    folder (setup_windows.cmd and setup_mac.sh download them there)."""
    env = os.environ.get("KOKORO_MODELS")
    return Path(env) if env else PROJECT / "models"


MODELS = _models_dir()
CACHE = PROJECT / "cache" / "tts"


def setup_hint(platform: str = sys.platform) -> str:
    """How to (re)run setup on this computer, as an instruction."""
    if platform == "win32":
        return "double-click setup_windows.cmd in the Spanish Practice folder"
    return "run ./setup_mac.sh in the Spanish Practice folder"


def missing_models(models_dir=None) -> list[str]:
    d = Path(models_dir) if models_dir is not None else MODELS
    return [f for f in MODEL_FILES if not (d / f).is_file()]


def models_missing_msg(models_dir=None, platform: str = sys.platform) -> str:
    d = Path(models_dir) if models_dir is not None else MODELS
    missing = missing_models(d) or list(MODEL_FILES)
    return (f"Your partner's voice files are missing ({', '.join(missing)} in {d}). "
            f"To get them, {setup_hint(platform)} ({PROJECT}), "
            "then open Spanish Practice again.")


SR = 16000          # mic / VAD / Whisper sample rate
CHUNK = 512         # Silero VAD frame size at 16 kHz (32 ms)
SIM_VOICE = "em_santa"  # voice used to fake "Trip" in SimSource


# --------------------------------------------------------------------- TTS
class TTS:
    """Kokoro wrapper. The model loads on first synth, not at construction."""

    def __init__(self, models_dir: Path = MODELS, cache_dir: Path = CACHE):
        self.models_dir = Path(models_dir)
        self.cache_dir = Path(cache_dir)
        self._k = None
        self.generated = 0  # number of real synth calls (tests use this)

    def _kokoro(self):
        if self._k is None:
            if missing_models(self.models_dir):
                raise ModelsMissing(models_missing_msg(self.models_dir))
            from kokoro_onnx import Kokoro
            self._k = Kokoro(str(self.models_dir / "kokoro-v1.0.onnx"),
                             str(self.models_dir / "voices-v1.0.bin"))
        return self._k

    def synth(self, text: str, voice: str, speed: float = 1.0):
        """Return (float32 audio, sample_rate)."""
        audio, sr = self._kokoro().create(text, voice=voice, speed=speed, lang="es")
        self.generated += 1
        return np.asarray(audio, dtype=np.float32), sr

    def cached(self, text: str, voice: str, speed: float = 1.0) -> Path:
        """Path to a wav of this line; synthesized only the first time."""
        key = hashlib.sha1(f"{voice}|{speed}|{text}".encode("utf-8")).hexdigest()
        path = self.cache_dir / f"{key}.wav"
        if not path.exists():
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            audio, sr = self.synth(text, voice, speed)
            tmp = path.with_name(path.stem + ".tmp.wav")  # atomic-ish write
            sf.write(tmp, audio, sr)
            for attempt in range(10):
                try:
                    os.replace(tmp, path)
                    break
                except PermissionError:   # Windows: antivirus still scanning the new file
                    if attempt == 9:
                        raise
                    time.sleep(0.1)
        return path


# ------------------------------------------------------------------ helpers
def to16k(audio: np.ndarray, sr: int) -> np.ndarray:
    """Resample mono audio to 16 kHz float32 by linear interpolation."""
    audio = np.asarray(audio, dtype=np.float32)
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sr == SR or len(audio) == 0:
        return audio.astype(np.float32)
    n_out = int(round(len(audio) * SR / sr))
    x_new = np.arange(n_out) * (sr / SR)
    return np.interp(x_new, np.arange(len(audio)), audio).astype(np.float32)


def load_wav(path) -> tuple[np.ndarray, int]:
    audio, sr = sf.read(str(path), dtype="float32")
    return audio, sr


def play(path_or_array, sr: int | None = None, enabled: bool = True) -> None:
    """Blocking playback. enabled=False is a silent no-op (tests, --mute)."""
    if not enabled:
        return
    import sounddevice as sd
    if isinstance(path_or_array, (str, Path)):
        audio, sr = load_wav(path_or_array)
    else:
        audio = np.asarray(path_or_array, dtype=np.float32)
        if sr is None:
            raise ValueError("sr is required when playing an array")
    sd.play(audio, sr)
    sd.wait()


# ---------------------------------------------------------------------- VAD
class StreamingVAD:
    """Silero VAD v6 fed one 512-sample chunk at a time.

    faster-whisper's own wrapper resets the LSTM state every call, so here we
    carry h, c and the 64-sample left context between chunks ourselves.
    """
    CONTEXT = 64

    def __init__(self):
        import onnxruntime
        from faster_whisper.vad import get_assets_path
        opts = onnxruntime.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        opts.log_severity_level = 4
        self.session = onnxruntime.InferenceSession(
            os.path.join(get_assets_path(), "silero_vad_v6.onnx"),
            providers=["CPUExecutionProvider"], sess_options=opts)
        self.reset()

    def reset(self) -> None:
        self.h = np.zeros((1, 1, 128), dtype=np.float32)
        self.c = np.zeros((1, 1, 128), dtype=np.float32)
        self.context = np.zeros(self.CONTEXT, dtype=np.float32)

    def process(self, chunk512: np.ndarray) -> float:
        chunk = np.asarray(chunk512, dtype=np.float32).reshape(-1)
        if len(chunk) != CHUNK:
            raise ValueError(f"expected {CHUNK} samples, got {len(chunk)}")
        x = np.concatenate([self.context, chunk])[None, :]
        prob, self.h, self.c = self.session.run(
            None, {"input": x, "h": self.h, "c": self.c})
        self.context = chunk[-self.CONTEXT:].copy()
        return float(np.asarray(prob).reshape(-1)[0])


# ------------------------------------------------------------------ sources
class MicError(UserError):
    """The microphone is blocked, or it stopped sending audio."""


# s of exact digital silence: the OS is blocking the mic. Longer on Windows, where
# a headset's mute switch or a driver noise gate can also send zeros while you think.
BLOCKED_AFTER = 5.0 if WINDOWS else 2.0
STALL_AFTER = 3.0     # s with no audio at all: the device went away


def blocked_msg(platform: str = sys.platform) -> str:
    """What to do when the OS keeps the microphone from the app."""
    if platform == "darwin":
        return ("macOS is blocking the microphone. Open System Settings > Privacy & "
                "Security > Microphone, turn on Spanish Practice (or Terminal, if you "
                "started it from Terminal), then quit and reopen it.")
    if platform == "win32":
        # A blocked mic on Windows either fails to open (PortAudio error -9999,
        # "Unanticipated host error") or opens and sends exact zeros. Both end here.
        return ("Windows is not letting Spanish Practice use the microphone. Open "
                "Settings > Privacy & security > Microphone and turn on \"Microphone "
                "access\" and \"Let desktop apps access your microphone\" (Windows 10: "
                "Settings > Privacy > Microphone). Check that the microphone is plugged "
                "in and not muted. Then close and reopen Spanish Practice.")
    return ("The microphone sends only silence. Check that it is not muted and that "
            "apps may use it (privacy settings), then restart.")


BLOCKED_MSG = blocked_msg()
STALLED_MSG = ("The microphone stopped sending audio (unplugged, or the headset switched "
               "away?). Pick the microphone again and restart.")


class MicSource:
    """Default (or given) input device, 16 kHz mono, as 512-sample chunks.

    Use as a context manager. mute() drops incoming audio (call it before TTS
    plays), unmute() + flush() afterwards so the partner's voice is never heard.
    chunks() raises MicError if the mic is blocked or stops delivering audio,
    instead of waiting forever for speech that cannot arrive.
    """

    def __init__(self, device=None):
        self.device = device
        self.q: queue.Queue = queue.Queue()
        self.muted = False
        self.stream = None
        self.frames = 0       # samples delivered (unmuted) since open
        self.live = False     # True once any non-zero sample arrives
        self.calls = 0        # callbacks since open, muted or not

    def _callback(self, indata, frames, time_info, status):
        self.calls += 1
        if not self.muted:
            x = indata[:, 0].copy()
            self.frames += len(x)
            if not self.live and np.any(x):
                self.live = True
            self.q.put(x)

    @property
    def blocked(self) -> bool:
        """A mic the OS blocks (macOS privacy) opens fine and delivers exact
        zeros; a real mic always has some noise."""
        return not self.live and self.frames >= BLOCKED_AFTER * SR

    def __enter__(self):
        import sounddevice as sd
        try:
            self.stream = sd.InputStream(samplerate=SR, channels=1, dtype="float32",
                                         blocksize=CHUNK, device=self.device,
                                         callback=self._callback)
            self.stream.start()
        except sd.PortAudioError as e:
            try:
                self._close()
            except Exception:
                pass
            if not WINDOWS:     # macOS opens a blocked mic fine (zeros, see blocked)
                raise
            # first line for gui.log / the terminal, last line for the dialog
            raise MicError(f"Could not open the microphone: {e}\n{BLOCKED_MSG}") from e
        return self

    def _close(self):
        stream, self.stream = self.stream, None
        if stream is not None:
            try:            # a device that went away can fail to stop
                stream.stop()
            finally:
                stream.close()

    def __exit__(self, *exc):
        try:
            self._close()
        except Exception:
            if exc[0] is None:      # never hide the error that ended the session
                raise
        return False

    def chunks(self):
        # Re-block in case the driver hands us a size other than 512.
        buf = np.zeros(0, dtype=np.float32)
        while True:
            try:
                data = self.q.get(timeout=STALL_AFTER)
            except queue.Empty:
                if WINDOWS and self.calls == 0:   # opened, but never sent anything
                    raise MicError(BLOCKED_MSG) from None
                raise MicError(STALLED_MSG) from None
            if self.blocked:
                raise MicError(BLOCKED_MSG)
            buf = np.concatenate([buf, data])
            while len(buf) >= CHUNK:
                yield buf[:CHUNK]
                buf = buf[CHUNK:]

    def mute(self):
        self.muted = True

    def unmute(self):
        self.muted = False

    def flush(self):
        while True:
            try:
                self.q.get_nowait()
            except queue.Empty:
                return


class SimSource:
    """Deterministic mic stand-in. Each script item is one listen's input:
    a list of ("silence", seconds) | ("audio", np16k) | ("text", spanish).
    chunks() plays the current item then endless silence; next_item() moves on.
    The caller (not Listener) calls next_item() between listens.
    """

    def __init__(self, script: list, tts: TTS | None = None, voice: str = SIM_VOICE):
        self.script = script
        self.tts = tts
        self.voice = voice
        self.index = 0

    def _render(self, item) -> np.ndarray:
        parts = []
        for kind, val in item:
            if kind == "silence":
                parts.append(np.zeros(int(round(val * SR)), dtype=np.float32))
            elif kind == "audio":
                parts.append(np.asarray(val, dtype=np.float32))
            elif kind == "text":
                if self.tts is None:
                    self.tts = TTS()
                audio, sr = load_wav(self.tts.cached(val, self.voice))
                parts.append(to16k(audio, sr))
            else:
                raise ValueError(f"unknown segment kind {kind!r}")
        return np.concatenate(parts) if parts else np.zeros(0, dtype=np.float32)

    def chunks(self):
        item = self.script[self.index] if self.index < len(self.script) else []
        audio = self._render(item)
        pad = (-len(audio)) % CHUNK
        audio = np.concatenate([audio, np.zeros(pad, dtype=np.float32)])
        for i in range(0, len(audio), CHUNK):
            yield audio[i:i + CHUNK]
        silence = np.zeros(CHUNK, dtype=np.float32)
        while True:
            yield silence

    def next_item(self):
        self.index += 1

    def mute(self):
        pass

    def unmute(self):
        pass

    def flush(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


# ----------------------------------------------------------------- listener
@dataclass
class Utterance:
    audio: np.ndarray      # 16 kHz float32, includes ~0.3 s pre-roll
    hesitation: float      # seconds from listen start to speech onset
    duration: float        # seconds of speech (onset to last voiced chunk)
    stalled: bool          # on_stall fired before the speaker began


class Listener:
    """Waits for one spoken turn and returns it, or None if nobody speaks."""

    ONSET = 0.1     # seconds of continuous speech needed to call it an onset
    PREROLL = 0.3   # seconds kept before onset so the first syllable survives

    def __init__(self, source, end_silence=1.5, stall=4.0, max_wait=25.0,
                 max_len=30.0, threshold=0.5, vad: StreamingVAD | None = None):
        self.source = source
        self.end_silence = end_silence
        self.stall = stall
        self.max_wait = max_wait
        self.max_len = max_len
        self.threshold = threshold
        self.vad = vad or StreamingVAD()

    def listen(self, on_stall=None) -> Utterance | None:
        sec = lambda n: n / SR                    # samples -> seconds
        onset_chunks = max(1, int(np.ceil(self.ONSET * SR / CHUNK)))
        pre = collections.deque(maxlen=int(np.ceil(self.PREROLL * SR / CHUNK)) + onset_chunks)
        off_thr = self.threshold - 0.15

        self.vad.reset()
        consumed = 0          # samples read since listen start
        run = 0               # consecutive speech chunks while waiting
        stalled = False
        onset = None          # sample index where speech began
        last_voiced = 0       # sample index at end of last voiced chunk
        silence = 0           # samples of trailing silence after onset
        rec: list[np.ndarray] = []

        for chunk in self.source.chunks():
            start = consumed
            consumed += len(chunk)
            p = self.vad.process(chunk)

            if onset is None:
                pre.append(chunk)
                run = run + 1 if p >= self.threshold else 0
                if run >= onset_chunks:
                    onset = start - (run - 1) * CHUNK
                    last_voiced = consumed
                    rec = list(pre)               # pre-roll + onset chunks
                    continue
                # Only stall when no speech run is under way: speech that began
                # just before the stall time must not trigger a hint.
                if not stalled and run == 0 and sec(consumed) >= self.stall:
                    stalled = True                # fire once, keep listening
                    if on_stall is not None:
                        on_stall()
                if sec(consumed) >= self.max_wait:
                    return None
                continue

            rec.append(chunk)
            if p >= off_thr:                      # hysteresis: still talking
                silence = 0
                if p >= self.threshold:
                    last_voiced = consumed
            else:
                silence += len(chunk)
            if sec(silence) >= self.end_silence or sec(consumed - onset) >= self.max_len:
                break

        # Trim most of the trailing silence, keeping a short tail for Whisper.
        audio = np.concatenate(rec)
        tail = consumed - last_voiced - int(0.2 * SR)
        if tail > 0:
            audio = audio[:len(audio) - tail]
        return Utterance(audio=audio, hesitation=sec(onset),
                         duration=sec(last_voiced - onset), stalled=stalled)
