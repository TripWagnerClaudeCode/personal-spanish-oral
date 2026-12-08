"""Step 0.3: Kokoro speaks Spanish lines, faster-whisper transcribes them back."""
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf
from faster_whisper import WhisperModel
from kokoro_onnx import Kokoro

from audio import MODELS, missing_models, models_missing_msg  # noqa: E402

if missing_models():
    sys.exit(models_missing_msg())
OUT = Path(__file__).parent / "cache" / "roundtrip"
OUT.mkdir(parents=True, exist_ok=True)
size = sys.argv[1] if len(sys.argv) > 1 else "small"

lines = [
    "Voy al campo en Maine con mi familia. Vamos a acampar y jugar a las cartas cerca de un lago.",
    "¡Qué ganga, es muy barato! Pago en efectivo.",
]
t = time.time()
k = Kokoro(str(MODELS / "kokoro-v1.0.onnx"), str(MODELS / "voices-v1.0.bin"))
print("kokoro load %.1fs; spanish voices:" % (time.time() - t),
      [v for v in k.get_voices() if v[:2] in ("ef", "em")])
t = time.time()
w = WhisperModel(size, device="cpu", compute_type="int8")
print(f"whisper {size} load {time.time() - t:.1f}s")

for voice in ("ef_dora", "em_alex", "em_santa"):
    for i, line in enumerate(lines):
        t = time.time()
        audio, sr = k.create(line, voice=voice, speed=1.0, lang="es")
        f = OUT / f"{voice}_{i}.wav"
        sf.write(f, audio, sr)
        tts = time.time() - t
        t = time.time()
        a16 = np.interp(np.arange(0, len(audio), sr / 16000), np.arange(len(audio)), audio).astype(np.float32)
        segs, _ = w.transcribe(a16, language="es", beam_size=5, vad_filter=True)
        text = " ".join(s.text.strip() for s in segs)
        print(f"[{voice}] tts {tts:.1f}s ({len(audio)/sr:.1f}s audio) asr {time.time()-t:.1f}s")
        print("   target:", line)
        print("   heard: ", text)
