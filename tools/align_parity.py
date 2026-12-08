"""Build the parity cases that keep web/align.js identical to align.py.

Runs align.py over every script line and variant (and many distorted copies
of them, plus random fuzz and Unicode edge cases) and writes the inputs with
Python's results to web/test/align_cases.json.  The JS test replays them:

    .venv/bin/python tools/align_parity.py
    node web/test/align.test.mjs

Output is deterministic (fixed random seed), so re-running it without
changing align.py gives the same file.
"""
from __future__ import annotations

import json
import random
import re
import sys
import unicodedata
from pathlib import Path

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from align import (LENIENCY, align, is_command, keyword_coverage,  # noqa: E402
                   normalize_words, number_words, phonetic_key, strip_accents)

OUT = ROOT / "web" / "test" / "align_cases.json"
SEED = 20261208


# ---------------------------------------------------------------- recording

class Cases:
    def __init__(self):
        self.items: list[dict] = []
        self.seen: set[str] = set()

    def _add(self, fn: str, args: list, **result):
        key = json.dumps([fn, args], ensure_ascii=False)
        if key in self.seen:
            return
        self.seen.add(key)
        self.items.append({"fn": fn, "args": args, **result})

    def align(self, target, heard):
        """One case per leniency level.  To keep the file small, a level whose
        result is identical to an earlier level's says {"same_as": level}
        instead of repeating it (the JS test still runs and checks it)."""
        done = {}
        for lv in LENIENCY:
            r = align(target, heard, lv)
            out = {
                # ops as [kind, target, heard, soft_kind] to keep the file small
                "ops": [[o.kind, o.target, o.heard, o.soft_kind] for o in r.ops],
                "missing": r.missing,
                "substituted": [list(p) for p in r.substituted],
                "extra": r.extra,
                "soft": [list(s) for s in r.soft],
                "n_target": r.n_target,
                "accuracy": r.accuracy,
                "perfect": r.perfect,
            }
            same = next((prev for prev, o in done.items() if o == out), None)
            if same:
                self._add("align", [target, heard, lv], same_as=same)
            else:
                self._add("align", [target, heard, lv], out=out)
            done[lv] = out

    def align_error(self, target, heard, leniency):
        try:
            align(target, heard, leniency)
        except ValueError:
            self._add("align", [target, heard, leniency], error="ValueError")
        else:
            raise AssertionError("expected ValueError")

    def normalize(self, text):
        self._add("normalizeWords", [text], out=normalize_words(text))

    def number(self, n):
        try:
            out = number_words(n)
        except ValueError:
            self._add("numberWords", [n], error="ValueError")
        else:
            self._add("numberWords", [n], out=out)

    def strip(self, w):
        self._add("stripAccents", [w], out=strip_accents(w))

    def key(self, w):
        self._add("phoneticKey", [w], out=phonetic_key(w))

    def keywords(self, kws, heard):
        cov, miss = keyword_coverage(kws, heard)
        self._add("keywordCoverage", [kws, heard], out=[cov, miss])

    def command(self, heard, phrase="otra vez"):
        self._add("isCommand", [heard, phrase], out=is_command(heard, phrase))


# ---------------------------------------------------------------- source lines

def load_lines():
    """[(slug, n, text, vocab)] for every script turn, plus the variants."""
    turns, variants = [], {}
    for path in sorted((ROOT / "scripts").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for t in data["turns"]:
            turns.append((data["slug"], t["n"], t["text"], t.get("vocab", [])))
    vdata = json.loads((ROOT / "variants.json").read_text(encoding="utf-8"))
    for slug, by_turn in vdata.items():
        for n, entry in by_turn.items():
            variants[(slug, int(n))] = entry
    return turns, variants


# Extra lines so numbers, % and word breaks get exercised in a realistic
# sentence even if the scripts have few of them.
SYNTHETIC = [
    "Cuesta cuarenta y nueve dólares.",
    "La camisa cuesta treinta dólares y los pantalones, cuarenta.",
    "Hay una rebaja del treinta por ciento hoy.",
    "Tengo veintidós años y mi hermana tiene dieciséis.",
    "Son quinientos setenta pesos, no ciento uno.",
    "El vuelo sale a las siete y llega a las doce.",
    "Cuesta cien dólares. ¡Qué ganga!",
    "¿Adónde vas? ¿A dónde quieres ir primero?",
    "¡Hola, Owen! ¿Qué tal? ¿Por qué no vamos al centro?",
    "Novecientos noventa y nueve, cero, uno, dos, tres.",
]

NEAR_RESPELL = [  # spelling-only respellings (same sound in Spanish)
    ("qu", "k"), ("ce", "se"), ("ci", "si"), ("z", "s"), ("v", "b"),
    ("b", "v"), ("ll", "y"), ("ca", "ka"), ("co", "ko"), ("y", "ll"),
]
NEAR_SOUND = {  # one sound off
    "a": "e", "e": "i", "i": "e", "o": "u", "u": "o", "á": "a", "é": "e",
    "p": "b", "t": "d", "d": "t", "g": "j", "r": "l", "m": "n", "n": "m",
    "ñ": "n", "s": "z", "l": "r", "f": "p",
}
UNRELATED = ["elefante", "computadora", "zapato", "río", "verde", "ayer",
             "nunca", "mesa", "lápiz", "sol", "guitarra", "tú", "la", "y"]
EXTRA_WORDS = ["y", "el", "la", "que", "muy", "también", "bueno", "eh",
               "pues", "hoy", "entonces", "sí"]
SPLITS_MERGES = [  # (from, to) literal swaps Whisper is known to make
    ("adónde", "a dónde"), ("Adónde", "A dónde"), ("a dónde", "adónde"),
    ("A dónde", "Adónde"), ("qué tal", "kital"), ("Qué tal", "Kital"),
    ("qué tal", "quétal"), ("Qué tal", "ketal"), ("porque", "por qué"),
    ("por qué", "porque"), ("Por qué", "Porque"), ("también", "tan bien"),
    ("del", "de el"), (" al ", " a el "), ("Al ", "A el "), ("sino", "si no"),
    ("aeropuerto", "aero puerto"), ("vamos a", "vamosa"), ("a la", "ala"),
    ("de la", "dela"), ("Hasta pronto", "Hastapronto"),
]

WORD = re.compile(r"[^\W_]+")


def number_phrases():
    """Number words -> digits, longest phrase first ("cuarenta y nueve" -> "49")."""
    table = {" ".join(number_words(n)): str(n) for n in range(1000)}
    table["por ciento"] = "%"
    phrases = sorted(table, key=len, reverse=True)
    pattern = re.compile(r"(?<![^\W_])(" + "|".join(map(re.escape, phrases)) + r")(?![^\W_])",
                         re.IGNORECASE)
    return lambda text: pattern.sub(lambda m: table[m.group(1).lower()], text)


to_digits = number_phrases()


def word_spans(text):
    return [m.span() for m in WORD.finditer(text)]


def replace_span(text, span, new):
    a, b = span
    return text[:a] + new + text[b:]


def respell(word, rng):
    options = [(a, b) for a, b in NEAR_RESPELL if a in word.lower()]
    if word[:1].lower() in "aeiou":
        options.append(("^", "h"))
    elif word[:1].lower() == "h":
        options.append(("^h", ""))
    if not options:
        return None
    a, b = rng.choice(options)
    if a == "^":
        return b + word
    if a == "^h":
        return word[1:]
    i = word.lower().index(a)
    return word[:i] + b + word[i + len(a):]


def sound_off(word, rng):
    spots = [i for i, ch in enumerate(word) if ch.lower() in NEAR_SOUND]
    if not spots:
        return None
    i = rng.choice(spots)
    return word[:i] + NEAR_SOUND[word[i].lower()] + word[i + 1:]


def distortions(text, rng):
    """Heard versions of `text`: (a) through (h) from the parity plan."""
    out = [text,                                                    # (a)
           re.sub(r"\s+", " ", "".join(                             # (b)
               ch for ch in text.lower()
               if not unicodedata.category(ch).startswith("P"))).strip(),
           strip_accents(text),                                     # (c)
           "".join(ch for ch in unicodedata.normalize("NFD", text)  # (c) ñ too
                   if not unicodedata.combining(ch)),
           text.upper()]
    spans = word_spans(text)
    if spans:
        # (d) drop one word: a random one, and a short one if there is one
        drops = {rng.randrange(len(spans))}
        short = [k for k, (a, b) in enumerate(spans) if b - a <= 3]
        if short:
            drops.add(rng.choice(short))
        for k in sorted(drops):
            out.append(replace_span(text, spans[k], ""))
        # (e) swap a word for a near-sound word and for an unrelated word
        k = rng.randrange(len(spans))
        w = text[spans[k][0]:spans[k][1]]
        for near in (respell(w, rng), sound_off(w, rng)):
            if near:
                out.append(replace_span(text, spans[k], near))
        out.append(replace_span(text, spans[k], rng.choice(UNRELATED)))
        # (f) an extra word
        a, _ = spans[rng.randrange(len(spans))]
        out.append(text[:a] + rng.choice(EXTRA_WORDS) + " " + text[a:])
        # (h) generic merge of two neighbors, plain and respelled, and a split
        if len(spans) >= 2:
            k = rng.randrange(len(spans) - 1)
            (a, _), (_, b) = spans[k], spans[k + 1]
            joined = re.sub(r"[\W_]+", "", text[a:b])
            out.append(text[:a] + joined + text[b:])
            alt = sound_off(joined, rng) or respell(joined, rng)
            if alt:
                out.append(text[:a] + alt + text[b:])
        long_words = [s for s in spans if s[1] - s[0] >= 4]
        if long_words:
            a, b = rng.choice(long_words)
            cut = rng.randrange(a + 1, b)
            out.append(text[:cut] + " " + text[cut:])
    # (g) numbers as digits
    digits = to_digits(text)
    if digits != text:
        out.append(digits)
    # (h) known split/merge slips
    for old, new in SPLITS_MERGES:
        if old in text:
            out.append(text.replace(old, new, 1))
    seen, uniq = set(), []
    for h in out:
        if h not in seen:
            seen.add(h)
            uniq.append(h)
    return uniq


# ---------------------------------------------------------------- fuzz

FUZZ_VOCAB = [
    "a", "adónde", "dónde", "donde", "qué", "que", "tal", "kital", "ketal",
    "quétal", "al", "el", "la", "las", "los", "y", "e", "o", "hoy", "voy",
    "oy", "caja", "queja", "hola", "ola", "gola", "vez", "bes", "otra",
    "mucho", "mucha", "muko", "año", "ano", "anio", "niño", "nino", "buscando",
    "buscandoi", "por", "favor", "ciento", "cien", "30", "49", "100", "7",
    "treinta", "cuarenta", "nueve", "siete", "dólares", "dolares", "calle",
    "caye", "Maine", "Mayne", "escalamos", "escalámos", "eskalanos",
    "pingüino", "pinguino", "Ñandú", "chocolate", "chokolate", "cc", "porque",
    "Francia", "Italia", "vendí", "vende", "veinticinco", "cinco", "aeropuerto",
    "aero", "puerto", "tan", "bien", "también", "de", "del", "mi", "mis",
    "30%", "¿", "¡", "...", "—", "hermano", "hermana", "ermano", "llave",
    "yave", "zapato", "sapato", "cena", "sena", "queso", "keso",
]


def fuzz_pairs(rng, count):
    pairs = []
    for _ in range(count):
        target = [rng.choice(FUZZ_VOCAB) for _ in range(rng.randint(0, 7))]
        mode = rng.random()
        if mode < 0.2:
            heard = [rng.choice(FUZZ_VOCAB) for _ in range(rng.randint(0, 7))]
        else:
            heard = list(target)
            for _ in range(rng.randint(1, 3)):
                r = rng.random()
                if heard and r < 0.25:
                    heard.pop(rng.randrange(len(heard)))
                elif r < 0.45:
                    heard.insert(rng.randint(0, len(heard)), rng.choice(FUZZ_VOCAB))
                elif heard and r < 0.65:
                    heard[rng.randrange(len(heard))] = rng.choice(FUZZ_VOCAB)
                elif len(heard) >= 2 and r < 0.8:
                    k = rng.randrange(len(heard) - 1)
                    heard[k:k + 2] = [heard[k] + heard[k + 1]]
                elif heard:
                    k = rng.randrange(len(heard))
                    w = heard[k]
                    if len(w) >= 2:
                        cut = rng.randrange(1, len(w))
                        heard[k:k + 1] = [w[:cut], w[cut:]]
        pairs.append((" ".join(target), " ".join(heard)))
    return pairs


# ---------------------------------------------------------------- edge cases

UNICODE_EDGE = [
    "", " ", "\t\n", "¡¿...?!", "Ñandú ÑANDÚ ñandu nandu", "AÑO año ano",
    "n\u0303o N\u0303ANDU\u0301", "cafe\u0301 pingu\u0308ino", "n\u0301\u0303",
    "ñ\u0303 n\u0303\u0303", "İstanbul", "ΟΔΟΣ οδος Σ", "Straße STRASSE",
    "ﬁesta", "hola_mundo", "bien-estar", "o'clock", "hola 👋 amigo",
    "hola\u00a0amigo\u2028y\u2029bien\r\nya", "007", "0", "1000", "999",
    "0999", "00000000000000000049", "١٢٣", "４９", "۴۹", "𝟒𝟗", "12abc",
    "abc12", "3.14", "1,000", "50%", "%", "100%", "x²", "½ taza", "Ⅻ",
    # letters whose NFD holds a class-0 mark (Tamil AU, Tibetan GHA/KSSA/
    # DDHA+DHA, Myanmar UU, Balinese TEDUNG), precomposed and decomposed
    "\u0b94", "\u0f43 \u0f69 \u0f4d\u0f52", "\u0f42\u0fb7 \u0f40\u0fb5",
    "\u1026", "\u1b06 \u1b12", "Ǆ ǅ ǆ", "ŉ", "ſ", "\u212a", "\u212b",  # Kelvin sign, Angstrom sign
    "CHOCOLATE chch hhh", "llll lll", "ququ", "ccee", "Mississippi",
    "¿Qué tal?", "que tal", "keso", "ce ci ca", "\x00ch",
    "x\r\r\u2028\u2028\n\ny", "𐐀𐐁𐐂 𐐨𐐩", "𝒸𝒶𝒿𝒶 𝒸𝒶𝒿",
]

# Letters outside the BMP: lengths and distances must count code points, not
# UTF-16 units (a 3-letter word here is 6 units long in JS).
ASTRAL_PAIRS = [
    ("𝒸𝒶𝒿", "𝒸𝒶𝑒"), ("𝒸𝒶𝒿𝒶", "𝒸𝒶𝒿𝑒"), ("𝒸𝒶𝒿𝒶𝓈", "𝒸𝒶𝒿𝑒𝓈"),
    ("𝒸𝒶𝒿 𝒶𝓈", "𝒸𝒶𝒿𝒶𝓈"), ("𝒸𝒶𝒿𝒶𝓈", "𝒸𝒶 𝒿𝒶𝓈"), ("𝒸𝒶𝒿𝒶𝓈", "𝒸𝒶 𝒿𝑒𝓈"),
    ("𐐀𐐁𐐂", "𐐨𐐩𐐪"), ("𐐀𐐁𐐂𐐃", "𐐨𐐩𐐫𐐫"), ("hola 𝒸𝒶", "hola 𝒸𝑒"),
    ("eskalamos", "eskala𝓂os"), ("eskalamos", "eskala𝓂𝑜s"),
    ("𝒸𝒶𝒿𝒶𝓈𝒸𝒶𝒿", "𝒸𝒶𝒿𝒶𝓈𝒸𝑒𝑒"),  # is_command: 1 slip per 8 code points
]

TEST_ALIGN_PY = [  # every align() call in tests/test_align.py
    ("Cuesta cien dólares.", "Cuesta cien dólares."),
    ("¡Hola, Owen! ¿Qué tal?", "hola owen qué tal"),
    ("Yo tengo mi pasaporte.", "Yo tengo pasaporte"),
    ("Pago en efectivo.", "Pago con efectivo"),
    ("Vamos en auto.", "Vamos en el auto"),
    ("¿Qué tal?", "que tal"),
    ("¡Qué ganga, es muy barato!", "que Ganga, es muy barato."),
    ("Voy al campo en Maine.", "Voy al campo en Mayne."),
    ("¡hoy vendí cinco!", "hoy vende cinco"),
    ("Cuesta treinta dólares.", "cuesta 30 dólares"),
    ("La camisa cuesta treinta dólares y los pantalones, cuarenta.",
     "la camisa cuesta 30 dólares y pantalones cuarenta"),
    ("con la rebaja son cuarenta y nueve.", "Con la rebaja son 49."),
    ("una rebaja del treinta por ciento", "una rebaja del 30%"),
    ("Salgo a las siete de la mañana.", ""),
    ("", ""), ("", "hola"),
    ("Hola.", "esto es algo totalmente distinto"),
    ("tengo mucho sueño", "tengo mucha sueño"),
    ("Primero vamos en autobús al aeropuerto.",
     "primero vamos autobús al gran aeropuerto"),
    ("Pago en efectivo hoy", "pago con efectivo ya mismo"),
    ("Yo tengo mi pasaporte.", "yo tengo pasaporte bueno"),
    ("Hola Owen", "hola"),
    ("caja", "queja"), ("hola", "gola"), ("Francia", "Italia"),
    ("hoy", "voy"), ("la", "el"),
    ("Bien, gracias. ¿Qué estás buscando hoy?", "Bien gracias que estás buscando."),
    ("Viajo con mis padres.", "Viajo con mis padres y abuelos."),
    ("Bien, gracias. ¿Qué estás buscando hoy?", "Bien, gracias que estás buscando."),
    ("Viajo con mis padres, mis abuelos y mi hermano.",
     "Viajo con mis padres, mis abuelos mi hermano."),
    ("¿Adónde quieres ir primero?", "¿A dónde quieres ir primero?"),
    ("¡Hola, Owen! ¿Qué tal?", "Hola, Owen Kital."),
    ("¿Adónde quieres ir?", "¿A quién quieres ir?"),
    ("hoy vendí cinco", "hoy veinticinco"),
    ("a la playa", "a la playa"),
    (None, "hola"), ("hola", None),
]

COMMAND_HEARD = [
    "Otra vez.", "otra vez", "¡Otra vez!", "otra vez por favor",
    "Otra vez, por favor.", "otravez", "Otra bes", "otra cosa", "",
    "Otra vez voy a la tienda", "vez", "¡Hola, Owen! ¿Qué tal?", "otra",
    "por favor", "Por favor, otra vez", "otra vez por favor por favor",
    "OTRA VEZ", "hotra bez", "otra ves", "otro vez", "otras veces",
    "una vez", "otra vez más", "Ayuda.", "ayuda por favor", "ayudar",
    "Repite.", "repítelo", "Más despacio.", "mas despacio", "más rápido",
    "Siguiente.", "siguiente por favor", "seguiente", "No sé.", "no se",
    "nosé", "vez otra", "ot ra vez", "otra  vez...", "¿Otra vez?",
    "30", "treinta", "favor", "por", "por favor otra vez por favor",
]
COMMAND_PHRASES = ["otra vez", "ayuda", "repite", "más despacio", "siguiente",
                   "no sé", "", "treinta"]


# ---------------------------------------------------------------- build

def build() -> Cases:
    rng = random.Random(SEED)
    c = Cases()
    turns, variants = load_lines()

    # every script line and every variant, against its distortions (a)-(h)
    lines = [text for _, _, text, _ in turns]
    for (slug, n), entry in sorted(variants.items()):
        lines.extend(entry.get("variants", []))
    lines.extend(SYNTHETIC)
    for text in lines:
        for heard in distortions(text, rng):
            c.align(text, heard)
        # digits on the target side too ("30" in the script, words heard)
        digits = to_digits(text)
        if digits != text:
            c.align(digits, text)

    # (i) the variants as "heard" against the script line
    for slug, n, text, vocab in turns:
        for v in variants.get((slug, n), {}).get("variants", []):
            c.align(text, v)

    # everything tests/test_align.py checks
    for target, heard in TEST_ALIGN_PY:
        c.align(target, heard)
    texts = {(slug, n): text for slug, n, text, _ in turns}
    for slug, n, text, _ in turns:
        if text.startswith("Este abrigo negro"):
            c.align(text, "este abrigo negro es muy popular hoy vende cinco")
    if ("las-vacaciones", 13) in texts:
        c.align(texts["las-vacaciones", 13],
                "voy al campo en Mayne con mi familia vamos a acampar y jugar "
                "a las cartas en el bosque")
    for text in texts.values():
        for old, new in (("adónde", "a dónde"), ("A dónde", "Adónde")):
            if old in text:
                c.align(text, text.replace(old, new))
    for lv in ("lenient", "", "Strict", "STRICT"):
        c.align_error("a", "a", lv)

    # random fuzz over a small, tricky vocabulary (ties, short words, breaks)
    for target, heard in fuzz_pairs(rng, 1500):
        c.align(target, heard)

    # Unicode edge cases, as lines and against each other
    for target, heard in ASTRAL_PAIRS:
        c.align(target, heard)
        c.align(heard, target)
        c.command(heard, target)
    for text in UNICODE_EDGE:
        c.normalize(text)
        c.align(text, text)
        c.align(text, strip_accents(text))
        c.align(text, rng.choice(UNICODE_EDGE))

    # normalize / number words / strip_accents / phonetic_key
    for text in lines + UNICODE_EDGE:
        c.normalize(text)
    for n in list(range(-2, 1003)):
        c.number(n)
    words = set()
    for text in lines + UNICODE_EDGE + FUZZ_VOCAB:
        words.update(normalize_words(text))
        words.update(text.split())
    for w in sorted(words) + UNICODE_EDGE + [
            "qué", "vendí", "mañana", "pingüino", "Maine", "Mayne", "vez", "bes",
            "hola", "ola", "calle", "caye", "queso", "keso", "cena", "sena",
            "vende", "mucho", "muko", "ÑANDÚ", "N\u0303", "n\u0303\u0301",
            "ñ\u0303", "a\u0303", "ccc", "chch", "lll"]:
        c.strip(w)
        c.key(w)

    # keyword coverage: bold vocab and variant keywords against many transcripts
    for slug, n, text, vocab in turns:
        entry = variants.get((slug, n), {})
        kw_sets = [vocab, entry.get("keywords", []), vocab + entry.get("keywords", [])]
        heards = [text, *entry.get("variants", []), *distortions(text, rng)[:8], ""]
        for kws in kw_sets:
            for heard in heards:
                c.keywords(kws, heard)
    c.keywords(["pasaje de ida y vuelta", "en autobús", "aeropuerto"],
               "Vamos al aeropuerto en autobus")
    c.keywords(["pasaje de ida y vuelta", "en autobús", "aeropuerto"],
               "tengo un pasaje de vuelta y de ida")
    c.keywords(["almacén", "rebaja"], "el almacen tiene rebajas")
    c.keywords([], "hola")
    c.keywords(["abrigo"], "")
    c.keywords(["", "¿?", "30%", "treinta por ciento", "Ñandú"],
               "nandu 30 por ciento ñandú")

    # is_command
    for phrase in COMMAND_PHRASES:
        for heard in COMMAND_HEARD:
            c.command(heard, phrase)
    for text in lines:
        c.command(text)
    return c


def main():
    cases = build().items
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8", newline="\n") as f:
        f.write("[\n")
        for k, case in enumerate(cases):
            f.write(json.dumps(case, ensure_ascii=False, separators=(",", ":")))
            f.write(",\n" if k < len(cases) - 1 else "\n")
        f.write("]\n")
    counts: dict[str, int] = {}
    for case in cases:
        counts[case["fn"]] = counts.get(case["fn"], 0) + 1
    print(f"wrote {len(cases)} cases to {OUT.relative_to(ROOT)}: "
          + ", ".join(f"{fn} {k}" for fn, k in counts.items()))


if __name__ == "__main__":
    main()
