"""Checks variants.json against the parsed scripts.

Self-contained on purpose (no import of align.py) so it runs even if the
align module is mid-edit by another agent.
"""
import json
import re
import unicodedata
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SLUGS = ["las-vacaciones", "de-compras"]


def _words(text):
    """Lowercase, strip accents (keep ñ), drop punctuation -> list of words."""
    text = text.lower().replace("ñ", "\0")  # protect ñ from NFD stripping
    text = "".join(c for c in unicodedata.normalize("NFD", text)
                   if unicodedata.category(c) != "Mn").replace("\0", "ñ")
    return re.findall(r"[a-zñ0-9]+", text)


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class TestVariants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.variants = _load(ROOT / "variants.json")  # also proves JSON is valid
        cls.scripts = {s: _load(ROOT / "scripts" / f"{s}.json") for s in SLUGS}

    def test_every_turn_covered_and_no_strays(self):
        for slug, script in self.scripts.items():
            self.assertIn(slug, self.variants)
            want = {str(t["n"]) for t in script["turns"]}
            self.assertEqual(set(self.variants[slug]), want, slug)

    def test_variant_counts_and_differ_from_original(self):
        for slug, script in self.scripts.items():
            for t in script["turns"]:
                entry = self.variants[slug][str(t["n"])]
                vs = entry["variants"]
                self.assertTrue(3 <= len(vs) <= 5, f"{slug} {t['n']}: {len(vs)}")
                orig = _words(t["text"])
                seen = set()
                for v in vs:
                    self.assertIsInstance(v, str)
                    w = tuple(_words(v))
                    self.assertTrue(w, f"{slug} {t['n']}: empty variant")
                    self.assertNotEqual(list(w), orig, f"{slug} {t['n']}: {v!r}")
                    self.assertNotIn(w, seen, f"{slug} {t['n']}: duplicate {v!r}")
                    seen.add(w)

    def test_keywords_come_from_original(self):
        for slug, script in self.scripts.items():
            for t in script["turns"]:
                kws = self.variants[slug][str(t["n"])]["keywords"]
                self.assertTrue(1 <= len(kws) <= 6, f"{slug} {t['n']}: {kws}")
                orig = set(_words(t["text"]))
                for kw in kws:
                    kw_words = _words(kw)
                    self.assertTrue(kw_words, f"{slug} {t['n']}: empty keyword")
                    missing = [w for w in kw_words if w not in orig]
                    self.assertFalse(missing, f"{slug} {t['n']}: {kw!r} not in line")


if __name__ == "__main__":
    unittest.main()
