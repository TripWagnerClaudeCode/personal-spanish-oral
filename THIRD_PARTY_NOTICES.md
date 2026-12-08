# Third-party notices

This repository contains only this project's own files: the Python code, the setup scripts,
the tests, the two dialogue scripts with `variants.json`, and the icon in `assets/`. It ships
**no model weights and no third-party packages**. The setup scripts download the software
and models below onto your computer, and each keeps its own license.

How the licenses below were checked (December 2026):

- Python packages: the installed package metadata (`License-Expression`, `License`,
  license classifiers, and the license files in each `*.dist-info` folder) for the exact
  versions in `requirements.lock`, installed on macOS (Apple Silicon). Windows installs the
  same versions. Their Windows builds bundle the Windows versions of the same native
  libraries.
- Models and upstream projects: the Hugging Face model cards and the projects' GitHub
  repositories (license files and READMEs).
- Anything marked **not verified** could not be confirmed that way.

## Models

| Model | Where setup gets it | Where it is saved | Used for | License |
|---|---|---|---|---|
| **Kokoro-82M** v1.0 text-to-speech by hexgrad: `kokoro-v1.0.onnx` and `voices-v1.0.bin` | the `model-files-v1.0` release of [thewh1teagle/kokoro-onnx](https://github.com/thewh1teagle/kokoro-onnx) on GitHub | `models/` | your partner's voice, spoken hints, "Hear my line" | **Apache-2.0** for the model weights and voices ([model card](https://huggingface.co/hexgrad/Kokoro-82M)). The kokoro-onnx repository is MIT. Its release notes say `kokoro-v1.0.onnx` is an optimized export from [taylorchu/kokoro-onnx](https://github.com/taylorchu/kokoro-onnx) (MIT). |
| **Whisper small** in CTranslate2 format ([Systran/faster-whisper-small](https://huggingface.co/Systran/faster-whisper-small)) | Hugging Face | `~/.cache/huggingface/hub` (Windows: `%USERPROFILE%\.cache\huggingface\hub`) | transcribing what you say | **MIT** (model card). It is Systran's conversion of OpenAI's Whisper small. OpenAI releases Whisper's code and model weights under MIT ([openai/whisper](https://github.com/openai/whisper)). The `openai/whisper-small` copy on Hugging Face, which the conversion names as its source, is tagged Apache-2.0. |
| **Silero VAD** v6 (`silero_vad_v6.onnx`) | included in the faster-whisper package | `.venv` | detecting when you start and stop speaking | **MIT** ([snakers4/silero-vad](https://github.com/snakers4/silero-vad)) |

The Kokoro model card also lists the data the model was trained on and the licenses of that
data.

## Tools the setup installs

| Tool | Used for | License |
|---|---|---|
| [uv](https://github.com/astral-sh/uv) by Astral | installs Python and the packages. If it is missing, `setup_windows.ps1` installs it with the official installer from astral.sh, and `setup_mac.sh` offers to (or you install it yourself, for example with Homebrew). | **Apache-2.0 OR MIT** (uv README) |
| Python 3.12 (CPython), the standalone build from [python-build-standalone](https://github.com/astral-sh/python-build-standalone), installed by uv | runs the app | **Python Software Foundation License Version 2** (`LICENSE.txt` in the installed Python). The build project's own files are MPL-2.0. |
| Tcl/Tk, included with that Python | draws the window (tkinter) | **Tcl/Tk license**, a permissive BSD-style license ([tcl-lang.org](https://www.tcl-lang.org/software/tcltk/license.html)). No license file was found in the installed copy. |
| Microsoft Visual C++ Redistributable (x64), Windows only | the C++ runtime (`msvcp140.dll`) that native packages such as onnxruntime and ctranslate2 need. `setup_windows.ps1` downloads it from Microsoft (`aka.ms`) and installs it only if the app's packages cannot load without it; Windows asks for permission first. | **Microsoft Software License Terms** for the Visual C++ Redistributable: proprietary, free to install. Not part of this repository. |

## GPL components used for text-to-speech

kokoro-onnx turns Spanish text into speech sounds (phonemes) with phonemizer, which calls the
eSpeak NG library. These are installed from PyPI as dependencies of kokoro-onnx. This
repository does not include, copy or modify them.

| Package | Version | License |
|---|---|---|
| phonemizer | 3.6.0 | **GPL-3.0-or-later** (classifier "GPLv3+" and the package's `LICENSE` file) |
| espeakng-loader | 0.2.4 | The package metadata states no license. Its repository, [thewh1teagle/espeakng-loader](https://github.com/thewh1teagle/espeakng-loader), is MIT. It bundles the eSpeak NG library and language data (`libespeak-ng`, `espeak-ng-data`). |
| eSpeak NG (bundled in espeakng-loader) | | **GPL-3.0-or-later** ([espeak-ng](https://github.com/espeak-ng/espeak-ng) README) |

## Python packages

All versions are pinned in `requirements.lock`.

### Speech and audio

| Package | Version | License | Used for |
|---|---|---|---|
| kokoro-onnx | 0.6.1 | MIT (license file; the metadata has no License field) | runs the Kokoro model |
| onnxruntime | 1.30.0 | MIT (Microsoft). `onnxruntime/ThirdPartyNotices.txt` in the package lists what it bundles. | runs Kokoro and Silero VAD |
| faster-whisper | 1.2.1 | MIT | speech recognition |
| ctranslate2 | 4.9.1 | MIT (metadata License field; the package has no license file) | runs the Whisper model |
| tokenizers | 0.23.3 | Apache-2.0 (classifier) | Whisper's tokenizer |
| huggingface-hub | 2.6.0 | Apache-2.0 | downloads the Whisper model |
| hf-xet | 1.8.0 | Apache-2.0 | download backend for huggingface-hub |
| av (PyAV) | 19.0.2 | BSD-3-Clause | required by faster-whisper. The package bundles FFmpeg and codec libraries (libavcodec, libx264, libx265, libvpx, libopus and others). Their licenses were **not verified** here. |
| numpy | 2.5.4 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | audio arrays |
| sounddevice | 0.5.6 | MIT. Bundles PortAudio, which uses an MIT-style license (PortAudio `LICENSE.txt`). | microphone and playback |
| soundfile | 0.14.0 | BSD-3-Clause. Bundles libsndfile, LGPL-2.1 (`_soundfile_data/COPYING`). `licensing/license_notes.md` in the package lists the libraries inside libsndfile. | reading and writing voice clips |

### PDF parsing (only `parse_scripts.py`)

| Package | Version | License |
|---|---|---|
| pdfplumber | 0.11.11 | MIT (classifier) |
| pdfminer.six | 20260107 | MIT |
| pypdfium2 | 5.15.2 | "BSD-3-Clause, Apache-2.0, dependency licenses" (metadata). Bundles PDFium; the package's `BUILD_LICENSES` folder has the details. |
| cryptography | 51.0.1 | Apache-2.0 OR BSD-3-Clause |
| charset-normalizer | 3.5.3 | MIT |
| pillow | 13.0.0 | MIT-CMU |

### Other dependencies

| Package | Version | License |
|---|---|---|
| anyio | 4.16.0 | MIT |
| attrs | 26.1.0 | MIT |
| cffi | 2.1.1 | MIT-0 |
| click | 8.5.1 | BSD-3-Clause |
| cloudpickle | 3.1.3 | BSD-3-Clause |
| colorama | 0.4.6 | BSD (classifier "BSD License" and license file) |
| dlinfo | 2.0.0 | MIT |
| filelock | 4.3.3 | MIT |
| flatbuffers | 25.12.19 | Apache-2.0 |
| fsspec | 2026.9.0 | BSD-3-Clause |
| h11 | 0.16.0 | MIT |
| httpcore2 | 2.18.1 | BSD-3-Clause |
| httpx2 | 2.18.1 | BSD-3-Clause |
| idna | 3.21 | BSD-3-Clause |
| joblib | 1.6.0 | BSD-3-Clause |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause |
| protobuf | 7.36.2 | BSD-3-Clause ("3-Clause BSD License") |
| pycparser | 3.12 | BSD-3-Clause |
| PyYAML | 6.0.4 | MIT |
| tqdm | 4.70.1 | MPL-2.0 AND MIT |
| truststore | 0.10.5 | MIT |
| typing_extensions | 4.16.0 | PSF-2.0 |
