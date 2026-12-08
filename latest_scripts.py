"""For the installed Windows app only: fetch the newest dialogue scripts from
the public GitHub repo when the app starts, so script edits pushed to GitHub
reach everyone without reinstalling.

Offline, or if anything downloaded looks wrong, the last good download (or the
copy built into the app) is used. Source installs (setup_windows.cmd,
setup_mac.sh) never call this: they read scripts/ from their own folder.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import urllib.request
from pathlib import Path

REPO = "TripWagnerClaudeCode/personal-spanish-oral"
BRANCH = "main"
TIMEOUT = 6  # seconds per request; offline fails fast


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "spanish-practice-app"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read()


def _check_script(data: bytes, slug: str) -> None:
    s = json.loads(data.decode("utf-8"))
    turns = s["turns"]
    if s.get("slug") != slug or not isinstance(turns, list) or not turns:
        raise ValueError(f"{slug}.json does not look like a script")
    for t in turns:
        if not isinstance(t["n"], int) or t["speaker"] not in ("A", "B") or not t["text"].strip():
            raise ValueError(f"{slug}.json: bad turn {t.get('n')}")


def update(dest: Path) -> str:
    """Download scripts/*.json and variants.json into dest/scripts and
    dest/variants.json. Returns a one-line status for the log; never raises."""
    try:
        dest.mkdir(parents=True, exist_ok=True)
        listing = json.loads(_get(
            f"https://api.github.com/repos/{REPO}/contents/scripts?ref={BRANCH}"))
        files = {}
        for item in listing:
            name = item.get("name", "")
            if item.get("type") == "file" and name.endswith(".json"):
                data = _get(item["download_url"])
                _check_script(data, name[:-5])
                files[name] = data
        if not files:
            return "no scripts online; kept the current ones"
        variants = _get(f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/variants.json")
        if not isinstance(json.loads(variants.decode("utf-8")), dict):
            raise ValueError("variants.json does not look right")
        # everything checked: swap the folder in, then the variants file
        tmp = Path(tempfile.mkdtemp(prefix="scripts-", dir=dest))
        for name, data in files.items():
            (tmp / name).write_bytes(data)
        current, old = dest / "scripts", dest / "scripts.old"
        shutil.rmtree(old, ignore_errors=True)
        if current.exists():
            current.rename(old)
        tmp.rename(current)
        shutil.rmtree(old, ignore_errors=True)
        part = dest / "variants.json.part"
        part.write_bytes(variants)
        os.replace(part, dest / "variants.json")
        return f"scripts updated from GitHub ({', '.join(sorted(files))})"
    except Exception as e:
        return f"scripts not updated, using the last copy ({type(e).__name__}: {e})"


def use(dest: Path, study) -> bool:
    """Point study at the downloaded scripts if a complete copy is there."""
    scripts, variants = dest / "scripts", dest / "variants.json"
    if scripts.is_dir() and any(scripts.glob("*.json")) and variants.is_file():
        study.SCRIPTS = scripts
        study.VARIANTS = variants
        return True
    return False
