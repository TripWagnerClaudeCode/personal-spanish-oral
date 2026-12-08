"""faster-whisper wrapper. Always feed a float32 16 kHz numpy array (the
installed PyAV cannot decode files, so never pass a path)."""
from __future__ import annotations

import os
from pathlib import Path

import numpy as np

# what faster-whisper needs from a downloaded model (without tokenizer.json it
# would fetch a tokenizer from the internet)
MODEL_FILES = ("config.json", "model.bin", "tokenizer.json")


class ASR:
    def __init__(self, size: str = "small", prompt: str | None = None):
        self.size = size
        # Optional Whisper initial_prompt. Listing the script's proper nouns
        # ("Owen, Trip, Maine, ...") stops "Owen" -> "joven", "Maine" -> "Mayne".
        self.prompt = prompt
        self._model = None

    def local_path(self) -> str | None:
        """Folder of the Whisper model if it is completely downloaded, else
        None. Never uses the network. The installed Windows app carries it in
        models/faster-whisper-<size>."""
        bundled = Path(__file__).resolve().parent / "models" / f"faster-whisper-{self.size}"
        if all((bundled / f).is_file() for f in MODEL_FILES):
            return str(bundled)
        try:
            from faster_whisper.utils import download_model
            path = download_model(self.size, local_files_only=True)
        except Exception:
            return None
        if all(os.path.isfile(os.path.join(path, f)) for f in MODEL_FILES):
            return path
        return None             # an interrupted download: get the rest

    def cached(self) -> bool:
        """True if the Whisper model is already downloaded (no network used)."""
        return self.local_path() is not None

    def _load(self):
        if self._model is None:
            from faster_whisper import WhisperModel
            path = self.local_path()
            if path:
                # downloaded before (or bundled): load it from disk without asking
                # Hugging Face for updates (no network at every start; works offline)
                self._model = WhisperModel(path, device="cpu", compute_type="int8")
                return self._model
            try:
                self._model = WhisperModel(self.size, device="cpu", compute_type="int8")
            except Exception as e:
                if self.cached():
                    raise
                # the first run downloads it from Hugging Face: say so, not a traceback
                from audio import UserError, setup_hint
                raise UserError(
                    f"Could not download the Whisper speech model '{self.size}': {e}\n"
                    "The speech model is downloaded once, the first time. Connect to the "
                    f"internet and start again (or {setup_hint()}).") from e
        return self._model

    def transcribe(self, audio16k: np.ndarray) -> str:
        audio = np.asarray(audio16k, dtype=np.float32).reshape(-1)
        if len(audio) < 0.3 * 16000:
            return ""
        segs, _ = self._load().transcribe(
            audio, language="es", beam_size=5, vad_filter=False,
            condition_on_previous_text=False, initial_prompt=self.prompt)
        return " ".join(s.text.strip() for s in segs).strip()
