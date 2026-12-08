"""Tests for align.py.  Run from the project folder:

    .venv/Scripts/python.exe -m unittest discover -s tests -p "test_align.py"
"""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from align import (align, is_command, keyword_coverage, normalize_words,  # noqa: E402
                   number_words, phonetic_key, render_diff, strip_accents)


def load_turns(slug):
    data = json.loads((ROOT / "scripts" / f"{slug}.json").read_text(encoding="utf-8"))
    return {t["n"]: t for t in data["turns"]}


class TestNormalize(unittest.TestCase):
    def test_punct_case_accents(self):
        self.assertEqual(normalize_words("¡Hola, Owen! ¿Qué tal?"),
                         ["hola", "owen", "qué", "tal"])
        self.assertEqual(normalize_words("«Sí» — dijo… \"bien\"; ¿no?"),
                         ["sí", "dijo", "bien", "no"])

    def test_numbers(self):
        self.assertEqual(normalize_words("30"), ["treinta"])
        self.assertEqual(normalize_words("49"), ["cuarenta", "y", "nueve"])
        self.assertEqual(normalize_words("7"), ["siete"])
        self.assertEqual(normalize_words("100"), ["cien"])
        self.assertEqual(normalize_words("30%"), ["treinta", "por", "ciento"])
        self.assertEqual(number_words(0), ["cero"])
        self.assertEqual(number_words(16), ["dieciséis"])
        self.assertEqual(number_words(22), ["veintidós"])
        self.assertEqual(number_words(101), ["ciento", "uno"])
        self.assertEqual(number_words(570), ["quinientos", "setenta"])
        self.assertEqual(number_words(999),
                         ["novecientos", "noventa", "y", "nueve"])

    def test_empty(self):
        self.assertEqual(normalize_words(""), [])
        self.assertEqual(normalize_words("¡¿...?!"), [])

    def test_strip_accents_keeps_enie(self):
        self.assertEqual(strip_accents("qué"), "que")
        self.assertEqual(strip_accents("vendí"), "vendi")
        self.assertEqual(strip_accents("mañana"), "mañana")
        self.assertEqual(strip_accents("pingüino"), "pinguino")

    def test_phonetic_key(self):
        self.assertEqual(phonetic_key("Maine"), phonetic_key("Mayne"))
        self.assertEqual(phonetic_key("vez"), phonetic_key("bes"))
        self.assertEqual(phonetic_key("hola"), phonetic_key("ola"))
        self.assertEqual(phonetic_key("calle"), phonetic_key("caye"))
        self.assertEqual(phonetic_key("queso"), phonetic_key("keso"))
        self.assertEqual(phonetic_key("cena"), phonetic_key("sena"))
        self.assertNotEqual(phonetic_key("vendí"), phonetic_key("vende"))
        self.assertNotEqual(phonetic_key("mucho"), phonetic_key("muko"))


class TestAlign(unittest.TestCase):
    def test_exact(self):
        r = align("Cuesta cien dólares.", "Cuesta cien dólares.")
        self.assertTrue(r.perfect)
        self.assertEqual(r.accuracy, 1.0)
        self.assertEqual(r.n_target, 3)
        self.assertEqual([o.kind for o in r.ops], ["ok"] * 3)

    def test_case_and_punct_ignored(self):
        r = align("¡Hola, Owen! ¿Qué tal?", "hola owen qué tal")
        self.assertTrue(r.perfect)
        self.assertEqual(r.soft, [])

    def test_missing(self):
        r = align("Yo tengo mi pasaporte.", "Yo tengo pasaporte")
        self.assertEqual(r.missing, ["mi"])
        self.assertFalse(r.perfect)
        self.assertAlmostEqual(r.accuracy, 0.75)
        self.assertEqual([o.kind for o in r.ops], ["ok", "ok", "missing", "ok"])

    def test_substitution(self):
        r = align("Pago en efectivo.", "Pago con efectivo")
        self.assertEqual(r.substituted, [("en", "con")])
        self.assertEqual(r.missing, [])
        self.assertEqual(r.extra, [])
        self.assertAlmostEqual(r.accuracy, 2 / 3)

    def test_extra(self):
        r = align("Vamos en auto.", "Vamos en el auto")
        self.assertEqual(r.extra, ["el"])
        self.assertEqual([o.kind for o in r.ops], ["ok", "ok", "extra", "ok"])
        self.assertAlmostEqual(r.accuracy, 2 / 3)

    def test_accent_only_is_soft(self):
        r = align("¿Qué tal?", "que tal")
        self.assertTrue(r.perfect)
        self.assertEqual(r.accuracy, 1.0)
        self.assertEqual(r.soft, [("qué", "que", "accent")])
        self.assertEqual(r.ops[0].kind, "soft")
        self.assertEqual(r.ops[0].soft_kind, "accent")

    def test_whisper_que_ganga(self):
        r = align("¡Qué ganga, es muy barato!", "que Ganga, es muy barato.")
        self.assertTrue(r.perfect)
        self.assertEqual(len(r.soft), 1)

    def test_spelling_only_proper_noun(self):
        r = align("Voy al campo en Maine.", "Voy al campo en Mayne.")
        self.assertTrue(r.perfect)
        self.assertEqual(r.soft, [("maine", "mayne", "spelling")])

    def test_one_letter_real_error(self):
        r = align("¡hoy vendí cinco!", "hoy vende cinco")
        self.assertFalse(r.perfect)
        self.assertEqual(r.substituted, [("vendí", "vende")])
        self.assertEqual(r.soft, [])

    def test_digits(self):
        r = align("Cuesta treinta dólares.", "cuesta 30 dólares")
        self.assertTrue(r.perfect)
        r = align("con la rebaja son cuarenta y nueve.", "Con la rebaja son 49.")
        self.assertTrue(r.perfect)
        r = align("una rebaja del treinta por ciento", "una rebaja del 30%")
        self.assertTrue(r.perfect)

    def test_empty_heard(self):
        r = align("Salgo a las siete de la mañana.", "")
        self.assertEqual(r.accuracy, 0.0)
        self.assertEqual(len(r.missing), 7)
        self.assertTrue(all(o.kind == "missing" for o in r.ops))

    def test_empty_target(self):
        self.assertTrue(align("", "").perfect)
        r = align("", "hola")
        self.assertEqual(r.extra, ["hola"])
        self.assertEqual(r.accuracy, 0.0)

    def test_accuracy_floor_zero(self):
        r = align("Hola.", "esto es algo totalmente distinto")
        self.assertEqual(r.accuracy, 0.0)

    def test_prefers_sub_over_missing_plus_extra(self):
        r = align("tengo mucho sueño", "tengo mucha sueño")
        self.assertEqual(r.substituted, [("mucho", "mucha")])
        self.assertEqual(r.missing, [])
        self.assertEqual(r.extra, [])

    def test_mixed_errors_alignment(self):
        r = align("Primero vamos en autobús al aeropuerto.",
                  "primero vamos autobús al gran aeropuerto")
        self.assertEqual(r.missing, ["en"])
        self.assertEqual(r.extra, ["gran"])
        self.assertEqual(r.substituted, [])


class TestRender(unittest.TestCase):
    def test_plain_markers(self):
        r = align("Pago en efectivo hoy", "pago con efectivo ya mismo")
        out = render_diff(r, color=False)
        self.assertNotIn("\033[", out)
        first = out.splitlines()[0]
        self.assertIn("~~en~~->con", first)
        self.assertIn("pago", first)

        r = align("Yo tengo mi pasaporte.", "yo tengo pasaporte bueno")
        first = render_diff(r, color=False).splitlines()[0]
        self.assertEqual(first, "yo tengo [mi] pasaporte +bueno")

    def test_soft_listed_gently(self):
        out = render_diff(align("¿Qué tal?", "que tal"), color=False)
        self.assertIn("Perfect", out)
        self.assertIn("not counted", out)
        self.assertIn("que≈qué", out)

    def test_color(self):
        out = render_diff(align("Hola Owen", "hola"), color=True)
        self.assertIn("\033[31m", out)   # red missing
        self.assertIn("\033[32m", out)   # green ok
        self.assertIn("Accuracy 50%", out)


class TestKeywords(unittest.TestCase):
    def test_phrases(self):
        kws = ["pasaje de ida y vuelta", "en autobús", "aeropuerto"]
        cov, miss = keyword_coverage(kws, "Vamos al aeropuerto en autobus")
        self.assertEqual(cov, ["en autobús", "aeropuerto"])
        self.assertEqual(miss, ["pasaje de ida y vuelta"])

        cov, miss = keyword_coverage(kws, "tengo un pasaje de vuelta y de ida")
        self.assertIn("pasaje de ida y vuelta", cov)

    def test_accent_insensitive(self):
        cov, miss = keyword_coverage(["almacén", "rebaja"], "el almacen tiene rebajas")
        self.assertEqual(cov, ["almacén"])
        self.assertEqual(miss, ["rebaja"])

    def test_empty(self):
        self.assertEqual(keyword_coverage([], "hola"), ([], []))
        self.assertEqual(keyword_coverage(["abrigo"], ""), ([], ["abrigo"]))


class TestCommand(unittest.TestCase):
    def test_yes(self):
        for s in ["Otra vez.", "otra vez", "¡Otra vez!", "otra vez por favor",
                  "Otra vez, por favor.", "otravez", "Otra bes"]:
            self.assertTrue(is_command(s), s)

    def test_no(self):
        for s in ["otra cosa", "", "Otra vez voy a la tienda", "vez",
                  "¡Hola, Owen! ¿Qué tal?"]:
            self.assertFalse(is_command(s), s)

    def test_custom_phrase(self):
        self.assertTrue(is_command("Ayuda.", phrase="ayuda"))
        self.assertFalse(is_command("otra vez", phrase="ayuda"))


class TestRealScripts(unittest.TestCase):
    def test_every_line_matches_itself(self):
        for slug in ("las-vacaciones", "de-compras"):
            for n, t in load_turns(slug).items():
                r = align(t["text"], t["text"])
                self.assertTrue(r.perfect, (slug, n))
                self.assertEqual(r.n_target, len(normalize_words(t["text"])))
                # Whisper-style transcript: no punctuation, lowercase, no accents
                plain = " ".join(strip_accents(w) for w in normalize_words(t["text"]))
                self.assertTrue(align(t["text"], plain).perfect, (slug, n))
                # bold vocab of the line is always covered by the line itself
                cov, miss = keyword_coverage(t["vocab"], t["text"])
                self.assertEqual(miss, [], (slug, n))

    def test_real_line_errors(self):
        compras = load_turns("de-compras")
        # a line from an earlier version of the script (numbers as digits)
        line = "La camisa cuesta treinta dólares y los pantalones, cuarenta."
        r = align(line, "la camisa cuesta 30 dólares y pantalones cuarenta")
        self.assertEqual(r.missing, ["los"])
        self.assertEqual(r.n_target, 9)
        self.assertAlmostEqual(r.accuracy, 8 / 9)

        line = next(t["text"] for t in compras.values() if t["text"].startswith("Este abrigo negro"))
        r = align(line, "este abrigo negro es muy popular hoy vende cinco")
        self.assertEqual(r.substituted, [("vendí", "vende")])

        vac = load_turns("las-vacaciones")
        line = vac[13]["text"]
        heard = ("voy al campo en Mayne con mi familia vamos a acampar y jugar "
                 "a las cartas en el bosque")
        r = align(line, heard)
        self.assertTrue(r.perfect)
        self.assertEqual(r.soft, [("maine", "mayne", "spelling")])


class TestWordBreaks(unittest.TestCase):
    """Whisper splitting or merging words is a soft spelling difference."""

    def test_leniency_levels(self):
        # (target, heard, strict, balanced, memorization) -> perfect?
        cases = [("caja", "queja", False, True, True),
                 ("hola", "gola", False, False, True),
                 ("Francia", "Italia", False, False, False),
                 ("hoy", "voy", False, False, False),     # short words: memory slip
                 ("la", "el", False, False, False)]
        for t, h, *want in cases:
            got = [align(t, h, lv).perfect for lv in ("strict", "balanced", "memorization")]
            self.assertEqual(got, want, (t, h))
        r = align("caja", "queja", "balanced")
        self.assertEqual(r.soft, [("caja", "queja", "sound")])
        self.assertIn("sounded close", render_diff(r, color=False))

    def test_leniency_never_forgives_memory_errors(self):
        for lv in ("balanced", "memorization"):
            r = align("Bien, gracias. ¿Qué estás buscando hoy?",
                      "Bien gracias que estás buscando.", lv)
            self.assertEqual(r.missing, ["hoy"])
            r = align("Viajo con mis padres.", "Viajo con mis padres y abuelos.", lv)
            self.assertEqual(r.extra, ["y", "abuelos"])
        with self.assertRaises(ValueError):
            align("a", "a", "lenient")

    def test_dropped_word_is_not_absorbed_by_merge(self):
        # Regression: fuzzy merge used to score "buscando"≈"buscando hoy".
        r = align("Bien, gracias. ¿Qué estás buscando hoy?",
                  "Bien, gracias que estás buscando.")
        self.assertFalse(r.perfect)
        self.assertEqual(r.missing, ["hoy"])
        r = align("Viajo con mis padres, mis abuelos y mi hermano.",
                  "Viajo con mis padres, mis abuelos mi hermano.")
        self.assertEqual(r.missing, ["y"])

    def test_split_adonde(self):
        r = align("¿Adónde quieres ir primero?", "¿A dónde quieres ir primero?")
        self.assertTrue(r.perfect)
        self.assertEqual(r.accuracy, 1.0)
        self.assertEqual(r.soft, [("adónde", "a dónde", "spelling")])
        self.assertIn("a dónde≈adónde", render_diff(r, color=False))

    def test_split_in_script_lines(self):
        vac = load_turns("las-vacaciones")
        compras = load_turns("de-compras")
        line = vac[12]["text"]                       # ... adónde vas ...
        heard = line.replace("adónde", "a dónde")
        self.assertNotEqual(heard, line)
        self.assertTrue(align(line, heard).perfect, heard)
        line = compras[4]["text"]                    # ... ¿A dónde vas?
        heard = line.replace("A dónde", "Adónde")    # merged the other way
        self.assertNotEqual(heard, line)
        self.assertTrue(align(line, heard).perfect, heard)

    def test_merge_que_tal(self):
        r = align("¡Hola, Owen! ¿Qué tal?", "Hola, Owen Kital.")
        self.assertTrue(r.perfect)
        self.assertEqual(r.soft, [("qué tal", "kital", "spelling")])
        self.assertEqual(r.n_target, 4)

    def test_real_errors_stay_hard(self):
        r = align("¿Adónde quieres ir?", "¿A quién quieres ir?")
        self.assertFalse(r.perfect)
        r = align("hoy vendí cinco", "hoy veinticinco")
        self.assertFalse(r.perfect)
        # a correct two-word reading still aligns word by word, not as a merge
        r = align("a la playa", "a la playa")
        self.assertEqual([o.kind for o in r.ops], ["ok", "ok", "ok"])


if __name__ == "__main__":
    unittest.main()
