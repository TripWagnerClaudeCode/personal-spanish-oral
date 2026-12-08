"""Build web/data/ for the browser version: manifest.json plus the partner's
recorded lines as MP3 (made with the same Kokoro voices as the desktop app).

    .venv/bin/python tools/build_web.py

Clips are named by a hash of voice + text, so a rebuild only voices lines that
changed. GitHub Actions (.github/workflows/pages.yml) runs this on every push
that touches scripts/ or variants.json and publishes web/ to GitHub Pages.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path

import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import study  # noqa: E402
from audio import TTS  # noqa: E402

OUT = ROOT / "web" / "data"
AUDIO = OUT / "audio"


def clip(tts: TTS, text: str, voice: str, made: list) -> str:
    name = hashlib.sha1(f"{voice}|{text}".encode("utf-8")).hexdigest()[:16] + ".mp3"
    path = AUDIO / name
    if not path.exists():
        audio, sr = tts.synth(text, voice)
        part = AUDIO / (name + ".part")
        sf.write(str(part), audio, sr, format="MP3")
        os.replace(part, path)
        made.append(name)
    return "audio/" + name


def main() -> int:
    AUDIO.mkdir(parents=True, exist_ok=True)
    tts = TTS()
    variants = study.load_variants()
    made: list[str] = []
    scripts = []
    t0 = time.time()
    for slug in study.list_slugs():
        s = study.load_script(slug)
        turns = []
        for t in s["turns"]:
            v = variants.get(slug, {}).get(str(t["n"]), {})
            turns.append({
                "n": t["n"], "speaker": t["speaker"], "text": t["text"], "en": t.get("en", ""),
                "vocab": t.get("vocab", []), "section": t.get("section"),
                "partner": clip(tts, t["text"], study.PARTNER_VOICE, made),
                "me": clip(tts, t["text"], study.ME_VOICE, made),
                "variants": [{"text": x, "audio": clip(tts, x, study.PARTNER_VOICE, made)}
                             for x in v.get("variants", [])],
                "keywords": v.get("keywords", []),
            })
        scripts.append({"slug": slug, "title": s.get("title", slug), "notes": s.get("notes", []),
                        "turns": turns})
        print(f"{slug}: {len(turns)} lines", flush=True)
    used = {Path(a).name for sc in scripts for t in sc["turns"]
            for a in [t["partner"], t["me"], *[x["audio"] for x in t["variants"]]]}
    stale = [p for p in AUDIO.glob("*.mp3") if p.name not in used]
    for p in stale:
        p.unlink()
    manifest = {
        "version": os.environ.get("GITHUB_SHA", "")[:12] or time.strftime("%Y%m%d%H%M%S"),
        "voices": {"partner": study.PARTNER_VOICE, "me": study.ME_VOICE},
        "names": dict(getattr(study, "NAMES", {"A": "Trip", "B": "Owen"})),
        "scripts": scripts,
    }
    (OUT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1),
                                       encoding="utf-8")
    size = sum(p.stat().st_size for p in AUDIO.glob("*.mp3")) / 1e6
    print(f"{len(used)} clips ({len(made)} new, {len(stale)} removed), {size:.1f} MB, "
          f"{time.time() - t0:.0f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
