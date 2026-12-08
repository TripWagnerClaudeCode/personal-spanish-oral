"""Parse the oral-exam PDF into scripts/<slug>.json (list of turns).

Layout facts (checked on the real PDF):
  - "Role-play: <title> (...)" in bold starts a script.
  - Spanish turns start with "A:" / "B:" in regular Calibri; may wrap onto
    more lines, and may continue after a blank line.
  - The English translation follows in Calibri-Italic.
  - Bold words inside a Spanish line are the chapter vocab words.
Anything else (notes, section headings) is kept as script/section metadata.

Usage: python parse_scripts.py "<pdf>" [outdir]
"""
import json
import re
import sys
import unicodedata
from pathlib import Path

import pdfplumber


def slugify(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def pdf_lines(path):
    """Yield (text, kind, bold_words) per visual line, in reading order."""
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            words = page.extract_words(extra_attrs=["fontname"], keep_blank_chars=False, use_text_flow=True)
            rows = []
            for w in words:
                if rows and abs(w["top"] - rows[-1][0]) < 3:
                    rows[-1][1].append(w)
                else:
                    rows.append([w["top"], [w]])
            for _, ws in rows:
                text = " ".join(w["text"] for w in ws).strip()
                if not text:
                    continue
                fonts = [w["fontname"] for w in ws]
                italic = sum("Italic" in f for f in fonts) > len(fonts) / 2
                # group consecutive bold words into phrases ("pasaje de ida y vuelta")
                bold_words, run = [], []
                for w in ws:
                    if "Bold" in w["fontname"]:
                        run.append(w["text"])
                    elif run:
                        bold_words.append(" ".join(run)); run = []
                if run:
                    bold_words.append(" ".join(run))
                kind = "en" if italic or looks_english(text) else "es"
                yield text, kind, bold_words


EN_WORDS = {"the", "you", "i", "my", "is", "are", "with", "who", "what", "and", "it's",
            "did", "yes", "lives", "saw", "your", "how", "we", "to", "of", "in", "who"}
ES_MARKS = set("¿¡ñáéíóú")


def looks_english(text):
    """Some translations in the PDF are not italic; catch them by vocabulary."""
    if TURN_RE.match(text) or any(c in ES_MARKS for c in text.lower()):
        return False
    toks = re.findall(r"[a-z']+", text.lower())
    return len(toks) >= 3 and sum(t in EN_WORDS for t in toks) / len(toks) >= 0.3


def tidy(s):
    s = re.sub(r"\s+([,.!?;:])", r"\1", s)
    s = re.sub(r"([¿¡])\s+", r"\1", s)
    return re.sub(r"\s{2,}", " ", s).strip()


TURN_RE = re.compile(r"^([AB]):\s*(.*)$")


def parse(path):
    scripts, cur, turn, section = [], None, None, None
    for text, kind, bold in pdf_lines(path):
        if text.startswith("Role-play:"):
            title = re.sub(r"\s*\(.*\)\s*$", "", text[len("Role-play:"):]).strip()
            cur = {"title": title, "slug": slugify(title), "notes": [], "turns": []}
            scripts.append(cur)
            turn, section = None, None
            continue
        if cur is None:
            continue
        m = TURN_RE.match(text) if kind == "es" else None
        if m:
            turn = {"n": len(cur["turns"]) + 1, "speaker": m.group(1), "text": m.group(2),
                    "en": "", "vocab": [b for b in bold if not TURN_RE.match(b + " ")],
                    "section": section, "_open": True}
            turn["vocab"] = [b.replace("A:", "").replace("B:", "").strip() for b in turn["vocab"]]
            cur["turns"].append(turn)
        elif kind == "es" and turn and turn["_open"]:
            turn["text"] += " " + text  # wrapped / continued Spanish line
            turn["vocab"] += bold
        elif kind == "en" and turn and (turn["_open"] or turn["en"]) and not turn.get("_closed"):
            turn["_open"] = False
            turn["en"] = (turn["en"] + " " + text).strip()
        else:
            # metadata: notes before first turn, or section headings / stage notes
            if turn:
                turn["_closed"] = True
            if re.match(r"^\d+\.\s", text):
                section = text
            elif cur["turns"] and section:
                section = section + " | " + text
            else:
                cur["notes"].append(text)
    for s in scripts:
        for t in s["turns"]:
            t.pop("_open", None)
            t.pop("_closed", None)
            t["text"] = tidy(t["text"])
            t["vocab"] = [re.sub(r"[^\wáéíóúñü ]+", "", v, flags=re.I).strip().lower() for v in t["vocab"]]
            t["vocab"] = [v for v in dict.fromkeys(t["vocab"]) if v]
    return scripts


def main():
    pdf = sys.argv[1]
    out = Path(sys.argv[2] if len(sys.argv) > 2 else "scripts")
    out.mkdir(exist_ok=True)
    for s in parse(pdf):
        p = out / f"{s['slug']}.json"
        p.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"{p}: {len(s['turns'])} turns")


if __name__ == "__main__":
    main()
