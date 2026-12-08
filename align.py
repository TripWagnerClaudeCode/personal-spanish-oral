"""Word-level alignment of a target Spanish line against what Whisper heard.

Used to score "say it word for word" practice: which words were missing,
wrong, or extra.  Differences that are only accents ("que" vs "qué") or only
spelling of a sound-alike ("Mayne" vs "Maine") are "soft": shown, never counted.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

# ---------------------------------------------------------------- numbers

_UNITS = ["cero", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete",
          "ocho", "nueve", "diez", "once", "doce", "trece", "catorce",
          "quince", "dieciséis", "diecisiete", "dieciocho", "diecinueve",
          "veinte", "veintiuno", "veintidós", "veintitrés", "veinticuatro",
          "veinticinco", "veintiséis", "veintisiete", "veintiocho",
          "veintinueve"]
_TENS = {3: "treinta", 4: "cuarenta", 5: "cincuenta", 6: "sesenta",
         7: "setenta", 8: "ochenta", 9: "noventa"}
_HUNDREDS = {1: "ciento", 2: "doscientos", 3: "trescientos",
             4: "cuatrocientos", 5: "quinientos", 6: "seiscientos",
             7: "setecientos", 8: "ochocientos", 9: "novecientos"}


def number_words(n: int) -> list[str]:
    """Spanish words for 0..999 ("49" -> ["cuarenta", "y", "nueve"])."""
    if not 0 <= n <= 999:
        raise ValueError(n)
    if n < 30:
        return [_UNITS[n]]
    if n < 100:
        tens, unit = divmod(n, 10)
        return [_TENS[tens]] + (["y", _UNITS[unit]] if unit else [])
    if n == 100:
        return ["cien"]
    hundreds, rest = divmod(n, 100)
    return [_HUNDREDS[hundreds]] + (number_words(rest) if rest else [])


# ---------------------------------------------------------------- normalizing

# A "word" is a run of letters/digits (any script, accents kept).  Everything
# else (¿¡«»"'.,;:!?…- and so on) is a separator.
_WORD_RE = re.compile(r"[^\W_]+")


def normalize_words(text: str) -> list[str]:
    """Lowercase, drop punctuation, keep accents, spell out numbers 0-999."""
    text = unicodedata.normalize("NFC", text or "").lower()
    text = text.replace("%", " por ciento ")
    words: list[str] = []
    for tok in _WORD_RE.findall(text):
        if tok.isdigit() and int(tok) <= 999:
            words.extend(number_words(int(tok)))
        else:
            words.append(tok)
    return words


def strip_accents(w: str) -> str:
    """Remove acute/grave/diaeresis marks; keep ñ (it is a different letter)."""
    out = []
    for ch in unicodedata.normalize("NFD", w):
        if unicodedata.combining(ch):
            if ch == "̃" and out and out[-1] in "nN":
                out.append(ch)  # keep the tilde of ñ
            continue
        out.append(ch)
    return unicodedata.normalize("NFC", "".join(out))


def phonetic_key(w: str) -> str:
    """Rough Spanish sound-alike key: words that sound the same share a key."""
    s = strip_accents(w.lower())
    s = s.replace("ch", "\x00")          # protect "ch" from the h-drop
    s = s.replace("ll", "y")
    s = s.replace("qu", "k")
    s = re.sub(r"c(?=[ei])", "s", s)
    s = s.replace("c", "k").replace("z", "s").replace("v", "b")
    s = s.replace("h", "").replace("y", "i")
    s = re.sub(r"(.)\1+", r"\1", s)      # collapse doubles (rr, ss, ...)
    return s.replace("\x00", "ch")


# ---------------------------------------------------------------- alignment

@dataclass
class Op:
    kind: str                 # "ok" | "soft" | "sub" | "missing" | "extra"
    target: str | None
    heard: str | None
    soft_kind: str | None = None   # "accent" | "spelling" | "sound" | None


@dataclass
class AlignResult:
    ops: list[Op]
    missing: list[str] = field(default_factory=list)
    substituted: list[tuple[str, str]] = field(default_factory=list)
    extra: list[str] = field(default_factory=list)
    soft: list[tuple[str, str, str]] = field(default_factory=list)
    n_target: int = 0
    accuracy: float = 0.0
    perfect: bool = False


# How forgiving to be about pronunciation (how a word SOUNDED to Whisper).
# Memorization errors - a missing word, an extra word, a different word,
# swapped short words - always count at every level.
LENIENCY = ("strict", "balanced", "memorization")


def _sounds_close(t: str, h: str, leniency: str) -> bool:
    """Is the heard word a mispronounced (or misheard) version of the target?

    balanced:     one sound off, words of 4+ sounds ("caja" ~ "queja").
    memorization: one sound off for 3-5 sounds, two for 6+ ("hola" ~ "gola",
                  "escalamos" ~ "escalámos" ~ "eskalanos").
    Words of 1-2 sounds ("a", "y", "el", "la", "hoy") are never forgiven:
    mixing those up is a memory slip, not an accent.
    """
    if leniency not in ("balanced", "memorization"):
        return False
    kt, kh = phonetic_key(t), phonetic_key(h)
    short = min(len(kt), len(kh))
    d = _char_distance(kt, kh)
    if leniency == "balanced":
        return short >= 4 and d <= 1
    return short >= 3 and d <= (1 if short < 6 else 2)


def _compare(t: str, h: str, leniency: str = "strict") -> tuple[str, str | None]:
    """Classify a target/heard word pair -> (kind, soft_kind)."""
    if t == h:
        return "ok", None
    if strip_accents(t) == strip_accents(h):
        return "soft", "accent"
    if phonetic_key(t) == phonetic_key(h):
        return "soft", "spelling"
    if _sounds_close(t, h, leniency):
        return "soft", "sound"
    return "sub", None


def _joined_match(a: str, b: str) -> bool:
    """True if two spellings of a run of sound are the same once word breaks
    are ignored: "adónde" vs "a"+"dónde", "qué"+"tal" vs "kital".

    Used only when Whisper splits one word in two or merges two into one,
    which says nothing about what was actually spoken.  Allows a one-letter
    slip in the sound-alike key for longer runs (Whisper's merged spellings
    are often slightly off).
    """
    if strip_accents(a) == strip_accents(b):
        return True
    ka, kb = phonetic_key(a), phonetic_key(b)
    if ka == kb:
        return True
    # Only a same-length one-letter slip ("ketal"/"kital"). A length change
    # could be a whole short word dropped or added ("buscando" vs
    # "buscando hoy" -> "buscandoi"), which must stay a hard error.
    return (len(ka) == len(kb) and len(ka) >= 5
            and sum(x != y for x, y in zip(ka, kb)) <= 1)


def align(target: str, heard: str, leniency: str = "strict") -> AlignResult:
    """Word-level Levenshtein alignment of target vs heard, with backtrace.

    leniency (see LENIENCY) only widens which 1:1 word pairs count as a soft
    pronunciation difference; it never forgives a missing or extra word.
    """
    if leniency not in LENIENCY:
        raise ValueError(f"leniency must be one of {LENIENCY}")
    T, H = normalize_words(target), normalize_words(heard)
    n, m = len(T), len(H)
    pair = [[_compare(T[i], H[j], leniency) for j in range(m)] for i in range(n)]

    # d[i][j] = cost of aligning T[:i] with H[:j], as a tuple
    # (errors, -matches): fewest errors first; among equal-error alignments
    # keep the one that lines up the most words (so "mi pasaporte" vs
    # "pasaporte bueno" is missing+ok+extra, not two substitutions).
    def step(c, err, match):
        return (c[0] + err, c[1] - match)

    # Whisper word-break slips, scored as soft spelling differences:
    # split = one target word heard as two words, merge = two heard as one.
    def split(i, j):
        return i >= 1 and j >= 2 and _joined_match(T[i - 1], H[j - 2] + H[j - 1])

    def merge(i, j):
        return i >= 2 and j >= 1 and _joined_match(T[i - 2] + T[i - 1], H[j - 1])

    d = [[(0, 0)] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        d[i][0] = (i, 0)
    for j in range(1, m + 1):
        d[0][j] = (j, 0)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            is_sub = pair[i - 1][j - 1][0] == "sub"
            cands = [step(d[i - 1][j - 1], is_sub, not is_sub),
                     step(d[i - 1][j], 1, 0),
                     step(d[i][j - 1], 1, 0)]
            if split(i, j):
                cands.append(step(d[i - 1][j - 2], 0, 1))
            if merge(i, j):
                cands.append(step(d[i - 2][j - 1], 0, 1))
            d[i][j] = min(cands)

    # Backtrace.  On ties prefer the diagonal (a substitution reads better
    # than a missing + extra pair), then missing, then extra.
    ops: list[Op] = []
    i, j = n, m
    while i or j:
        if i and j:
            kind, sk = pair[i - 1][j - 1]
            is_sub = kind == "sub"
            if d[i][j] == step(d[i - 1][j - 1], is_sub, not is_sub):
                ops.append(Op(kind, T[i - 1], H[j - 1], sk))
                i, j = i - 1, j - 1
                continue
            if split(i, j) and d[i][j] == step(d[i - 1][j - 2], 0, 1):
                ops.append(Op("soft", T[i - 1], f"{H[j - 2]} {H[j - 1]}", "spelling"))
                i, j = i - 1, j - 2
                continue
            if merge(i, j) and d[i][j] == step(d[i - 2][j - 1], 0, 1):
                ops.append(Op("soft", f"{T[i - 2]} {T[i - 1]}", H[j - 1], "spelling"))
                i, j = i - 2, j - 1
                continue
        if i and d[i][j] == step(d[i - 1][j], 1, 0):
            ops.append(Op("missing", T[i - 1], None))
            i -= 1
        else:
            ops.append(Op("extra", None, H[j - 1]))
            j -= 1
    ops.reverse()

    res = AlignResult(ops=ops, n_target=n)
    for op in ops:
        if op.kind == "missing":
            res.missing.append(op.target)
        elif op.kind == "sub":
            res.substituted.append((op.target, op.heard))
        elif op.kind == "extra":
            res.extra.append(op.heard)
        elif op.kind == "soft":
            res.soft.append((op.target, op.heard, op.soft_kind))
    errors = len(res.missing) + len(res.substituted) + len(res.extra)
    if n:
        res.accuracy = max(0.0, (n - errors) / n)
    else:
        res.accuracy = 0.0 if errors else 1.0
    res.perfect = errors == 0
    return res


# ---------------------------------------------------------------- rendering

_C = {"green": "\033[32m", "yellow": "\033[33m", "red": "\033[31m",
      "magenta": "\033[35m", "dim": "\033[2m", "reset": "\033[0m"}


def render_diff(res: AlignResult, color: bool = True) -> str:
    """Colored one-line diff of the target, a summary line, soft notes."""
    def paint(text: str, c: str) -> str:
        return f"{_C[c]}{text}{_C['reset']}" if color else text

    parts = []
    for op in res.ops:
        if op.kind == "ok":
            parts.append(paint(op.target, "green"))
        elif op.kind == "soft":
            parts.append(paint(op.target, "yellow"))
        elif op.kind == "missing":
            parts.append(paint(f"[{op.target}]", "red"))
        elif op.kind == "sub":
            parts.append(paint(f"~~{op.target}~~->{op.heard}", "red"))
        else:
            parts.append(paint(f"+{op.heard}", "magenta"))
    lines = [" ".join(parts)]

    if res.perfect:
        summary = f"Perfect! {res.n_target}/{res.n_target} words"
    else:
        bits = []
        if res.missing:
            bits.append(f"{len(res.missing)} missing")
        if res.substituted:
            bits.append(f"{len(res.substituted)} wrong")
        if res.extra:
            bits.append(f"{len(res.extra)} extra")
        summary = f"Accuracy {res.accuracy:.0%} ({', '.join(bits)})"
    lines.append(summary)

    spell = [(t, h) for t, h, k in res.soft if k != "sound"]
    sound = [(t, h) for t, h, k in res.soft if k == "sound"]
    if spell:
        pairs = ", ".join(f"{h}≈{t}" for t, h in spell)
        lines.append(paint(f"(accent/spelling only, not counted: {pairs})", "dim"))
    if sound:
        pairs = ", ".join(f"{h}≈{t}" for t, h in sound)
        lines.append(paint(f"(sounded close, not counted: {pairs})", "dim"))
    return "\n".join(lines)


# ---------------------------------------------------------------- helpers

def keyword_coverage(keywords: list[str], heard: str) -> tuple[list[str], list[str]]:
    """Split keywords into (covered, missed) by what was heard.

    A keyword phrase is covered when every one of its words appears somewhere
    in the transcript (any order), compared by sound-alike key so accents and
    Whisper spelling slips don't matter.
    """
    heard_keys = {phonetic_key(w) for w in normalize_words(heard)}
    covered, missed = [], []
    for kw in keywords:
        words = normalize_words(kw)
        ok = bool(words) and all(phonetic_key(w) in heard_keys for w in words)
        (covered if ok else missed).append(kw)
    return covered, missed


def _char_distance(a: str, b: str) -> int:
    """Plain character Levenshtein distance."""
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def is_command(heard: str, phrase: str = "otra vez") -> bool:
    """True if the transcript is (nearly) just the command phrase.

    "Otra vez.", "otra vez por favor" and small Whisper slips ("otravez")
    count; anything with different content ("otra cosa") does not.
    """
    words = normalize_words(heard)
    if words[-2:] == ["por", "favor"]:
        words = words[:-2]
    if not words:
        return False
    said = "".join(phonetic_key(w) for w in words)
    want = "".join(phonetic_key(w) for w in normalize_words(phrase))
    # allow ~1 slip per 8 characters of the phrase
    return _char_distance(said, want) <= max(1, len(want) // 8)
