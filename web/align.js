// align.js - word-by-word scoring of a Spanish line against what Whisper heard.
//
// A line-for-line port of align.py (the desktop app's scorer) for the browser
// version. It has no dependencies. For any input the Python version scores,
// it gives the same ops, the same tie-breaking, and the same accuracy number.
// If you change either file, change the other one too and re-run the parity
// test from the project folder:
//
//   .venv/bin/python tools/align_parity.py   (writes web/test/align_cases.json)
//   node web/test/align.test.mjs             (must print "0 mismatches")
//
// Differences that are only accents ("que" vs "qué") or only spelling of a
// sound-alike ("Mayne" vs "Maine") are "soft": shown, never counted.
//
// Python -> JS notes:
//   - Strings are walked by code point (Array.from / for...of), never by
//     UTF-16 unit, so lengths match Python's len().
//   - Python's [^\W_] is exactly [\p{L}\p{N}] for every character Python
//     knows (checked against Python 3.12 / Unicode 15.0).
//   - unicodedata.combining(ch) != 0 is \p{M} minus five marks that have
//     combining class 0 but can appear when a word is NFD-decomposed.
//   - Where Python raises ValueError (bad leniency, number_words out of range)
//     this throws a RangeError.

// ---------------------------------------------------------------- numbers

const UNITS = ["cero", "uno", "dos", "tres", "cuatro", "cinco", "seis", "siete",
  "ocho", "nueve", "diez", "once", "doce", "trece", "catorce",
  "quince", "dieciséis", "diecisiete", "dieciocho", "diecinueve",
  "veinte", "veintiuno", "veintidós", "veintitrés", "veinticuatro",
  "veinticinco", "veintiséis", "veintisiete", "veintiocho",
  "veintinueve"];
const TENS = {3: "treinta", 4: "cuarenta", 5: "cincuenta", 6: "sesenta",
  7: "setenta", 8: "ochenta", 9: "noventa"};
const HUNDREDS = {1: "ciento", 2: "doscientos", 3: "trescientos",
  4: "cuatrocientos", 5: "quinientos", 6: "seiscientos",
  7: "setecientos", 8: "ochocientos", 9: "novecientos"};

/** Spanish words for 0..999 (49 -> ["cuarenta", "y", "nueve"]). */
export function numberWords(n) {
  if (!Number.isInteger(n) || n < 0 || n > 999) {
    throw new RangeError(`numberWords: ${n} is not in 0..999`);
  }
  if (n < 30) return [UNITS[n]];
  if (n < 100) {
    const tens = Math.floor(n / 10), unit = n % 10;
    return [TENS[tens], ...(unit ? ["y", UNITS[unit]] : [])];
  }
  if (n === 100) return ["cien"];
  const hundreds = Math.floor(n / 100), rest = n % 100;
  return [HUNDREDS[hundreds], ...(rest ? numberWords(rest) : [])];
}

// ---------------------------------------------------------------- normalizing

// A "word" is a run of letters/digits (any script, accents kept). Everything
// else (¿¡«»"'.,;:!?…- and so on) is a separator. Same as Python's [^\W_]+.
const WORD_RE = /[\p{L}\p{N}]+/gu;
const DECIMAL_RE = /^\p{Nd}+$/u;
const IS_DECIMAL = /^\p{Nd}$/u;

/** Value 0-9 of one decimal digit of any script ("7", "٧", "７"). Unicode
 *  encodes every set of decimal digits as a contiguous run 0..9. */
function digitValue(ch) {
  const cp = ch.codePointAt(0);
  if (cp >= 0x30 && cp <= 0x39) return cp - 0x30;
  let zero = cp;
  while (zero > 0 && IS_DECIMAL.test(String.fromCodePoint(zero - 1))) zero--;
  return (cp - zero) % 10;
}

/** Python's `tok.isdigit() and int(tok) <= 999`, returning the int or null. */
function smallNumber(tok) {
  if (!DECIMAL_RE.test(tok)) return null;
  let value = 0;
  for (const ch of tok) {
    value = value * 10 + digitValue(ch);
    if (value > 999) return null;
  }
  return value;
}

/** Lowercase, drop punctuation, keep accents, spell out numbers 0-999. */
export function normalizeWords(text) {
  text = (text || "").normalize("NFC").toLowerCase();
  text = text.replaceAll("%", " por ciento ");
  const words = [];
  for (const tok of text.match(WORD_RE) || []) {
    const n = smallNumber(tok);
    if (n !== null) words.push(...numberWords(n));
    else words.push(tok);
  }
  return words;
}

// Marks that Python's unicodedata.combining() reports as class 0, so
// strip_accents keeps them. These are the only ones that can turn up in the
// NFD of a word character (Tamil AU, Tibetan GHA/KSSA..., Myanmar UU,
// Balinese TEDUNG letters).
const CLASS_ZERO_MARKS = new Set(["\u0bd7", "\u0fb5", "\u0fb7", "\u102e", "\u1b35"]);
const MARK_RE = /^\p{M}$/u;

function isCombining(ch) {
  return MARK_RE.test(ch) && !CLASS_ZERO_MARKS.has(ch);
}

/** Remove acute/grave/diaeresis marks; keep ñ (it is a different letter). */
export function stripAccents(w) {
  const out = [];
  for (const ch of w.normalize("NFD")) {
    if (isCombining(ch)) {
      const prev = out[out.length - 1];
      if (ch === "\u0303" && (prev === "n" || prev === "N")) {
        out.push(ch);  // keep the tilde of ñ
      }
      continue;
    }
    out.push(ch);
  }
  return out.join("").normalize("NFC");
}

/** Rough Spanish sound-alike key: words that sound the same share a key. */
export function phoneticKey(w) {
  let s = stripAccents(w.toLowerCase());
  s = s.replaceAll("ch", "\x00");          // protect "ch" from the h-drop
  s = s.replaceAll("ll", "y");
  s = s.replaceAll("qu", "k");
  s = s.replace(/c(?=[ei])/gu, "s");
  s = s.replaceAll("c", "k").replaceAll("z", "s").replaceAll("v", "b");
  s = s.replaceAll("h", "").replaceAll("y", "i");
  s = s.replace(/([^\n])\1+/gu, "$1");      // collapse doubles (rr, ss, ...)
  return s.replaceAll("\x00", "ch");
}

// ---------------------------------------------------------------- alignment

// How forgiving to be about pronunciation (how a word SOUNDED to Whisper).
// Memorization errors - a missing word, an extra word, a different word,
// swapped short words - always count at every level.
export const LENIENCY = ["strict", "balanced", "memorization"];

/** Length in code points, like Python's len(). */
function cpLen(s) {
  return Array.from(s).length;
}

/** Is the heard word a mispronounced (or misheard) version of the target?
 *
 *  balanced:     one sound off, words of 4+ sounds ("caja" ~ "queja").
 *  memorization: one sound off for 3-5 sounds, two for 6+ ("hola" ~ "gola",
 *                "escalamos" ~ "escalámos" ~ "eskalanos").
 *  Words of 1-2 sounds ("a", "y", "el", "la", "hoy") are never forgiven:
 *  mixing those up is a memory slip, not an accent.
 */
function soundsClose(t, h, leniency) {
  if (leniency !== "balanced" && leniency !== "memorization") return false;
  const kt = phoneticKey(t), kh = phoneticKey(h);
  const short = Math.min(cpLen(kt), cpLen(kh));
  const d = charDistance(kt, kh);
  if (leniency === "balanced") return short >= 4 && d <= 1;
  return short >= 3 && d <= (short < 6 ? 1 : 2);
}

/** Classify a target/heard word pair -> [kind, softKind]. */
function compare(t, h, leniency = "strict") {
  if (t === h) return ["ok", null];
  if (stripAccents(t) === stripAccents(h)) return ["soft", "accent"];
  if (phoneticKey(t) === phoneticKey(h)) return ["soft", "spelling"];
  if (soundsClose(t, h, leniency)) return ["soft", "sound"];
  return ["sub", null];
}

/** True if two spellings of a run of sound are the same once word breaks
 *  are ignored: "adónde" vs "a"+"dónde", "qué"+"tal" vs "kital".
 *
 *  Used only when Whisper splits one word in two or merges two into one,
 *  which says nothing about what was actually spoken. Allows a one-letter
 *  slip in the sound-alike key for longer runs (Whisper's merged spellings
 *  are often slightly off).
 */
function joinedMatch(a, b) {
  if (stripAccents(a) === stripAccents(b)) return true;
  const ka = Array.from(phoneticKey(a)), kb = Array.from(phoneticKey(b));
  if (ka.join("") === kb.join("")) return true;
  // Only a same-length one-letter slip ("ketal"/"kital"). A length change
  // could be a whole short word dropped or added ("buscando" vs
  // "buscando hoy" -> "buscandoi"), which must stay a hard error.
  if (ka.length !== kb.length || ka.length < 5) return false;
  let diffs = 0;
  for (let k = 0; k < ka.length; k++) if (ka[k] !== kb[k]) diffs++;
  return diffs <= 1;
}

// Alignment costs are pairs [errors, -matches], compared like Python tuples:
// fewest errors first; among equal-error alignments keep the one that lines
// up the most words (so "mi pasaporte" vs "pasaporte bueno" is
// missing+ok+extra, not two substitutions).
function step(c, err, match) {
  return [c[0] + err, c[1] - match];
}
function sameCost(a, b) {
  return a[0] === b[0] && a[1] === b[1];
}
function lessCost(a, b) {
  return a[0] < b[0] || (a[0] === b[0] && a[1] < b[1]);
}

/** Word-level Levenshtein alignment of target vs heard, with backtrace.
 *
 *  leniency ("strict" | "balanced" | "memorization") only widens which 1:1
 *  word pairs count as a soft pronunciation difference; it never forgives a
 *  missing or extra word.
 *
 *  Returns {ops: [{kind, target, heard, soft_kind}], missing: [t],
 *  substituted: [[t, h]], extra: [h], soft: [[t, h, soft_kind]],
 *  n_target, accuracy, perfect}. kind is "ok" | "soft" | "sub" | "missing" |
 *  "extra"; soft_kind is "accent" | "spelling" | "sound" | null.
 */
export function align(target, heard, leniency = "strict") {
  if (!LENIENCY.includes(leniency)) {
    throw new RangeError(`leniency must be one of ${LENIENCY.join(", ")}`);
  }
  const T = normalizeWords(target), H = normalizeWords(heard);
  const n = T.length, m = H.length;
  const pair = T.map((t) => H.map((h) => compare(t, h, leniency)));

  // Whisper word-break slips, scored as soft spelling differences:
  // split = one target word heard as two words, merge = two heard as one.
  const split = (i, j) => i >= 1 && j >= 2 && joinedMatch(T[i - 1], H[j - 2] + H[j - 1]);
  const merge = (i, j) => i >= 2 && j >= 1 && joinedMatch(T[i - 2] + T[i - 1], H[j - 1]);

  // d[i][j] = cost of aligning T[:i] with H[:j]
  const d = [];
  for (let i = 0; i <= n; i++) {
    d.push([]);
    for (let j = 0; j <= m; j++) d[i].push([0, 0]);
  }
  for (let i = 1; i <= n; i++) d[i][0] = [i, 0];
  for (let j = 1; j <= m; j++) d[0][j] = [j, 0];
  for (let i = 1; i <= n; i++) {
    for (let j = 1; j <= m; j++) {
      const isSub = pair[i - 1][j - 1][0] === "sub" ? 1 : 0;
      const cands = [step(d[i - 1][j - 1], isSub, 1 - isSub),
        step(d[i - 1][j], 1, 0),
        step(d[i][j - 1], 1, 0)];
      if (split(i, j)) cands.push(step(d[i - 1][j - 2], 0, 1));
      if (merge(i, j)) cands.push(step(d[i - 2][j - 1], 0, 1));
      let best = cands[0];
      for (const c of cands) if (lessCost(c, best)) best = c;
      d[i][j] = best;
    }
  }

  // Backtrace. On ties prefer the diagonal (a substitution reads better
  // than a missing + extra pair), then missing, then extra.
  const ops = [];
  const op = (kind, t, h, softKind = null) => ({kind, target: t, heard: h, soft_kind: softKind});
  let i = n, j = m;
  while (i || j) {
    if (i && j) {
      const [kind, sk] = pair[i - 1][j - 1];
      const isSub = kind === "sub" ? 1 : 0;
      if (sameCost(d[i][j], step(d[i - 1][j - 1], isSub, 1 - isSub))) {
        ops.push(op(kind, T[i - 1], H[j - 1], sk));
        i -= 1; j -= 1;
        continue;
      }
      if (split(i, j) && sameCost(d[i][j], step(d[i - 1][j - 2], 0, 1))) {
        ops.push(op("soft", T[i - 1], `${H[j - 2]} ${H[j - 1]}`, "spelling"));
        i -= 1; j -= 2;
        continue;
      }
      if (merge(i, j) && sameCost(d[i][j], step(d[i - 2][j - 1], 0, 1))) {
        ops.push(op("soft", `${T[i - 2]} ${T[i - 1]}`, H[j - 1], "spelling"));
        i -= 2; j -= 1;
        continue;
      }
    }
    if (i && sameCost(d[i][j], step(d[i - 1][j], 1, 0))) {
      ops.push(op("missing", T[i - 1], null));
      i -= 1;
    } else {
      ops.push(op("extra", null, H[j - 1]));
      j -= 1;
    }
  }
  ops.reverse();

  const res = {ops, missing: [], substituted: [], extra: [], soft: [],
    n_target: n, accuracy: 0, perfect: false};
  for (const o of ops) {
    if (o.kind === "missing") res.missing.push(o.target);
    else if (o.kind === "sub") res.substituted.push([o.target, o.heard]);
    else if (o.kind === "extra") res.extra.push(o.heard);
    else if (o.kind === "soft") res.soft.push([o.target, o.heard, o.soft_kind]);
  }
  const errors = res.missing.length + res.substituted.length + res.extra.length;
  if (n) res.accuracy = Math.max(0, (n - errors) / n);
  else res.accuracy = errors ? 0 : 1;
  res.perfect = errors === 0;
  return res;
}

// ---------------------------------------------------------------- helpers

/** Split keywords into [covered, missed] by what was heard.
 *
 *  A keyword phrase is covered when every one of its words appears somewhere
 *  in the transcript (any order), compared by sound-alike key so accents and
 *  Whisper spelling slips don't matter.
 */
export function keywordCoverage(keywords, heard) {
  const heardKeys = new Set(normalizeWords(heard).map(phoneticKey));
  const covered = [], missed = [];
  for (const kw of keywords) {
    const words = normalizeWords(kw);
    const ok = words.length > 0 && words.every((w) => heardKeys.has(phoneticKey(w)));
    (ok ? covered : missed).push(kw);
  }
  return [covered, missed];
}

/** Plain character Levenshtein distance (by code point). */
function charDistance(a, b) {
  const A = Array.from(a), B = Array.from(b);
  let prev = Array.from({length: B.length + 1}, (_, k) => k);
  for (let i = 1; i <= A.length; i++) {
    const cur = [i];
    for (let j = 1; j <= B.length; j++) {
      cur.push(Math.min(prev[j] + 1, cur[j - 1] + 1,
        prev[j - 1] + (A[i - 1] !== B[j - 1] ? 1 : 0)));
    }
    prev = cur;
  }
  return prev[prev.length - 1];
}

/** True if the transcript is (nearly) just the command phrase.
 *
 *  "Otra vez.", "otra vez por favor" and small Whisper slips ("otravez")
 *  count; anything with different content ("otra cosa") does not.
 */
export function isCommand(heard, phrase = "otra vez") {
  let words = normalizeWords(heard);
  if (words.length >= 2 && words[words.length - 2] === "por" && words[words.length - 1] === "favor") {
    words = words.slice(0, -2);
  }
  if (!words.length) return false;
  const said = words.map(phoneticKey).join("");
  const want = normalizeWords(phrase).map(phoneticKey).join("");
  // allow ~1 slip per 8 characters of the phrase
  return charDistance(said, want) <= Math.max(1, Math.floor(cpLen(want) / 8));
}
