// Parity test: web/align.js must give exactly what align.py gives.
//
//   .venv/bin/python tools/align_parity.py   (rebuilds align_cases.json from align.py)
//   node web/test/align.test.mjs
//
// Part 1 replays every case in align_cases.json and compares every field.
// Part 2 is a few direct asserts mirroring tests/test_align.py.
// Exits 1 on any mismatch. No npm packages.

import assert from "node:assert/strict";
import fs from "node:fs";
import * as A from "../align.js";

const here = (p) => new URL(p, import.meta.url);
const MAX_SHOWN = 12;

// ---------------------------------------------------------------- API shape

const API = ["align", "normalizeWords", "numberWords", "keywordCoverage", "isCommand"];
for (const name of API) {
  assert.equal(typeof A[name], "function", `align.js must export ${name}`);
}

// ---------------------------------------------------------------- part 1: parity

const FNS = {
  align: A.align,
  normalizeWords: A.normalizeWords,
  numberWords: A.numberWords,
  stripAccents: A.stripAccents,
  phoneticKey: A.phoneticKey,
  keywordCoverage: A.keywordCoverage,
  isCommand: A.isCommand,
};
const RESULT_FIELDS = ["ops", "missing", "substituted", "extra", "soft",
  "n_target", "accuracy", "perfect"];
const OP_FIELDS = ["kind", "target", "heard", "soft_kind"];

function same(a, b) {
  if (Array.isArray(a) || Array.isArray(b)) {
    return Array.isArray(a) && Array.isArray(b) && a.length === b.length &&
      a.every((x, k) => same(x, b[k]));
  }
  if (a && b && typeof a === "object" && typeof b === "object") {
    const ka = Object.keys(a).sort(), kb = Object.keys(b).sort();
    return same(ka, kb) && ka.every((k) => same(a[k], b[k]));
  }
  return a === b;
}

const sameKeys = (obj, keys) => same(Object.keys(obj).sort(), [...keys].sort());

/** Field-by-field differences between Python's align result and ours. */
function alignDiffs(want, got) {
  const diffs = [];
  if (!sameKeys(got, RESULT_FIELDS)) {
    diffs.push(["(fields)", RESULT_FIELDS, Object.keys(got)]);
  }
  const badOp = (got.ops || []).find((o) => !sameKeys(o, OP_FIELDS));
  if (badOp) diffs.push(["ops (fields)", OP_FIELDS, Object.keys(badOp)]);
  const gotOps = (got.ops || []).map((o) => OP_FIELDS.map((f) => o[f]));
  if (!same(want.ops, gotOps)) diffs.push(["ops", want.ops, gotOps]);
  for (const f of RESULT_FIELDS.slice(1)) {
    if (!same(want[f], got[f])) diffs.push([f, want[f], got[f]]);
  }
  return diffs;
}

const cases = JSON.parse(fs.readFileSync(here("./align_cases.json"), "utf8"));
const byArgs = new Map();
for (const c of cases) byArgs.set(JSON.stringify([c.fn, c.args]), c);

const mismatches = [];
const counts = {};
for (const [index, c] of cases.entries()) {
  counts[c.fn] = (counts[c.fn] || 0) + 1;
  let want = c.out;
  if (c.same_as) {
    const ref = byArgs.get(JSON.stringify([c.fn, [c.args[0], c.args[1], c.same_as]]));
    want = ref && ref.out;
    if (!want) {
      mismatches.push({index, c, field: "(fixture)", want: `same_as ${c.same_as}`, got: "missing"});
      continue;
    }
  }
  let got, error = null;
  try {
    got = FNS[c.fn](...c.args);
  } catch (e) {
    error = e;
  }
  if (c.error) {
    if (!(error instanceof RangeError)) {
      mismatches.push({index, c, field: "(error)", want: `throws (Python ${c.error})`,
        got: error ? String(error) : got});
    }
    continue;
  }
  if (error) {
    mismatches.push({index, c, field: "(error)", want, got: String(error.stack || error)});
    continue;
  }
  if (c.fn === "align") {
    for (const [field, w, g] of alignDiffs(want, got)) {
      mismatches.push({index, c, field, want: w, got: g});
    }
  } else if (!same(want, got)) {
    mismatches.push({index, c, field: "(return value)", want, got});
  }
}

const show = (x) => JSON.stringify(x);
for (const m of mismatches.slice(0, MAX_SHOWN)) {
  console.log(`MISMATCH case #${m.index} ${m.c.fn}(${show(m.c.args).slice(1, -1)})`);
  console.log(`  field:  ${m.field}`);
  console.log(`  python: ${show(m.want)}`);
  console.log(`  js:     ${show(m.got)}`);
}
if (mismatches.length > MAX_SHOWN) {
  console.log(`... and ${mismatches.length - MAX_SHOWN} more`);
}
const mismatchedCases = new Set(mismatches.map((m) => m.index)).size;
console.log(`parity: ${cases.length} cases (` +
  Object.entries(counts).map(([fn, k]) => `${fn} ${k}`).join(", ") +
  `), ${mismatchedCases} mismatches`);

// ---------------------------------------------------------------- part 2: direct asserts

const failures = [];
function check(name, fn) {
  try {
    fn();
  } catch (e) {
    failures.push(name);
    console.log(`FAIL ${name}: ${e.message}`);
  }
}

function loadTurns(slug) {
  const data = JSON.parse(fs.readFileSync(here(`../../scripts/${slug}.json`), "utf8"));
  return Object.fromEntries(data.turns.map((t) => [t.n, t]));
}
const kinds = (r) => r.ops.map((o) => o.kind);
const close = (a, b) => assert.ok(Math.abs(a - b) < 1e-9, `${a} != ${b}`);

check("normalize: punctuation, case, accents", () => {
  assert.deepEqual(A.normalizeWords("¡Hola, Owen! ¿Qué tal?"), ["hola", "owen", "qué", "tal"]);
  assert.deepEqual(A.normalizeWords("«Sí» — dijo… \"bien\"; ¿no?"), ["sí", "dijo", "bien", "no"]);
  assert.deepEqual(A.normalizeWords(""), []);
  assert.deepEqual(A.normalizeWords("¡¿...?!"), []);
});

check("normalize: numbers", () => {
  assert.deepEqual(A.normalizeWords("30"), ["treinta"]);
  assert.deepEqual(A.normalizeWords("49"), ["cuarenta", "y", "nueve"]);
  assert.deepEqual(A.normalizeWords("100"), ["cien"]);
  assert.deepEqual(A.normalizeWords("30%"), ["treinta", "por", "ciento"]);
  assert.deepEqual(A.numberWords(0), ["cero"]);
  assert.deepEqual(A.numberWords(16), ["dieciséis"]);
  assert.deepEqual(A.numberWords(22), ["veintidós"]);
  assert.deepEqual(A.numberWords(101), ["ciento", "uno"]);
  assert.deepEqual(A.numberWords(570), ["quinientos", "setenta"]);
  assert.deepEqual(A.numberWords(999), ["novecientos", "noventa", "y", "nueve"]);
  assert.throws(() => A.numberWords(1000), RangeError);
});

check("stripAccents keeps ñ, phoneticKey sound-alikes", () => {
  assert.equal(A.stripAccents("qué"), "que");
  assert.equal(A.stripAccents("mañana"), "mañana");
  assert.equal(A.stripAccents("pingüino"), "pinguino");
  assert.equal(A.phoneticKey("Maine"), A.phoneticKey("Mayne"));
  assert.equal(A.phoneticKey("vez"), A.phoneticKey("bes"));
  assert.equal(A.phoneticKey("calle"), A.phoneticKey("caye"));
  assert.equal(A.phoneticKey("cena"), A.phoneticKey("sena"));
  assert.notEqual(A.phoneticKey("vendí"), A.phoneticKey("vende"));
  assert.notEqual(A.phoneticKey("mucho"), A.phoneticKey("muko"));
});

check("align: exact, missing, substitution, extra", () => {
  let r = A.align("Cuesta cien dólares.", "Cuesta cien dólares.");
  assert.ok(r.perfect);
  assert.equal(r.accuracy, 1);
  assert.equal(r.n_target, 3);
  assert.deepEqual(kinds(r), ["ok", "ok", "ok"]);
  r = A.align("Yo tengo mi pasaporte.", "Yo tengo pasaporte");
  assert.deepEqual(r.missing, ["mi"]);
  close(r.accuracy, 0.75);
  assert.deepEqual(kinds(r), ["ok", "ok", "missing", "ok"]);
  r = A.align("Pago en efectivo.", "Pago con efectivo");
  assert.deepEqual(r.substituted, [["en", "con"]]);
  close(r.accuracy, 2 / 3);
  r = A.align("Vamos en auto.", "Vamos en el auto");
  assert.deepEqual(r.extra, ["el"]);
  assert.deepEqual(kinds(r), ["ok", "ok", "extra", "ok"]);
  r = A.align("Yo tengo mi pasaporte.", "yo tengo pasaporte bueno");
  assert.deepEqual(kinds(r), ["ok", "ok", "missing", "ok", "extra"]);
  assert.deepEqual(A.align("tengo mucho sueño", "tengo mucha sueño").substituted,
    [["mucho", "mucha"]]);
  r = A.align("Primero vamos en autobús al aeropuerto.", "primero vamos autobús al gran aeropuerto");
  assert.deepEqual([r.missing, r.extra, r.substituted], [["en"], ["gran"], []]);
});

check("align: soft accent/spelling, digits, empties", () => {
  let r = A.align("¿Qué tal?", "que tal");
  assert.ok(r.perfect);
  assert.deepEqual(r.soft, [["qué", "que", "accent"]]);
  assert.deepEqual(r.ops[0], {kind: "soft", target: "qué", heard: "que", soft_kind: "accent"});
  assert.deepEqual(A.align("Voy al campo en Maine.", "Voy al campo en Mayne.").soft,
    [["maine", "mayne", "spelling"]]);
  r = A.align("¡hoy vendí cinco!", "hoy vende cinco");
  assert.deepEqual([r.perfect, r.substituted, r.soft], [false, [["vendí", "vende"]], []]);
  assert.ok(A.align("con la rebaja son cuarenta y nueve.", "Con la rebaja son 49.").perfect);
  assert.ok(A.align("una rebaja del treinta por ciento", "una rebaja del 30%").perfect);
  r = A.align("Salgo a las siete de la mañana.", "");
  assert.equal(r.accuracy, 0);
  assert.equal(r.missing.length, 7);
  assert.ok(A.align("", "").perfect);
  assert.deepEqual(A.align("", "hola").extra, ["hola"]);
  assert.equal(A.align("Hola.", "esto es algo totalmente distinto").accuracy, 0);
  assert.equal(A.align("hola", "hola").ops[0].soft_kind, null);
});

check("align: leniency levels", () => {
  const rows = [["caja", "queja", false, true, true],
    ["hola", "gola", false, false, true],
    ["Francia", "Italia", false, false, false],
    ["hoy", "voy", false, false, false],
    ["la", "el", false, false, false]];
  for (const [t, h, ...want] of rows) {
    assert.deepEqual(A.LENIENCY.map((lv) => A.align(t, h, lv).perfect), want, `${t}/${h}`);
  }
  assert.deepEqual(A.align("caja", "queja", "balanced").soft, [["caja", "queja", "sound"]]);
  for (const lv of ["balanced", "memorization"]) {
    assert.deepEqual(A.align("Bien, gracias. ¿Qué estás buscando hoy?",
      "Bien gracias que estás buscando.", lv).missing, ["hoy"]);
    assert.deepEqual(A.align("Viajo con mis padres.", "Viajo con mis padres y abuelos.", lv).extra,
      ["y", "abuelos"]);
  }
  assert.throws(() => A.align("a", "a", "lenient"), RangeError);
});

check("align: word breaks (adónde / a dónde, qué tal / kital)", () => {
  let r = A.align("¿Adónde quieres ir primero?", "¿A dónde quieres ir primero?");
  assert.ok(r.perfect);
  assert.deepEqual(r.soft, [["adónde", "a dónde", "spelling"]]);
  r = A.align("¡Hola, Owen! ¿Qué tal?", "Hola, Owen Kital.");
  assert.ok(r.perfect);
  assert.deepEqual(r.soft, [["qué tal", "kital", "spelling"]]);
  assert.equal(r.n_target, 4);
  r = A.align("Bien, gracias. ¿Qué estás buscando hoy?", "Bien, gracias que estás buscando.");
  assert.deepEqual([r.perfect, r.missing], [false, ["hoy"]]);
  assert.deepEqual(A.align("Viajo con mis padres, mis abuelos y mi hermano.",
    "Viajo con mis padres, mis abuelos mi hermano.").missing, ["y"]);
  assert.ok(!A.align("¿Adónde quieres ir?", "¿A quién quieres ir?").perfect);
  assert.ok(!A.align("hoy vendí cinco", "hoy veinticinco").perfect);
  assert.deepEqual(kinds(A.align("a la playa", "a la playa")), ["ok", "ok", "ok"]);
});

check("real script lines", () => {
  for (const slug of ["las-vacaciones", "de-compras"]) {
    for (const [n, t] of Object.entries(loadTurns(slug))) {
      const r = A.align(t.text, t.text);
      assert.ok(r.perfect, `${slug} ${n}`);
      assert.equal(r.n_target, A.normalizeWords(t.text).length);
      const plain = A.normalizeWords(t.text).map(A.stripAccents).join(" ");
      assert.ok(A.align(t.text, plain).perfect, `${slug} ${n} plain`);
      assert.deepEqual(A.keywordCoverage(t.vocab, t.text)[1], [], `${slug} ${n} vocab`);
    }
  }
  const compras = loadTurns("de-compras"), vac = loadTurns("las-vacaciones");
  // a line from an earlier version of the script (numbers as digits)
  let r = A.align("La camisa cuesta treinta dólares y los pantalones, cuarenta.",
    "la camisa cuesta 30 dólares y pantalones cuarenta");
  assert.deepEqual(r.missing, ["los"]);
  assert.equal(r.n_target, 9);
  close(r.accuracy, 8 / 9);
  const abrigo = Object.values(compras).find((t) => t.text.startsWith("Este abrigo negro"));
  r = A.align(abrigo.text, "este abrigo negro es muy popular hoy vende cinco");
  assert.deepEqual(r.substituted, [["vendí", "vende"]]);
  r = A.align(vac[13].text, "voy al campo en Mayne con mi familia vamos a acampar y jugar " +
    "a las cartas en el bosque");
  assert.ok(r.perfect);
  assert.deepEqual(r.soft, [["maine", "mayne", "spelling"]]);
  const heard = vac[12].text.replace("adónde", "a dónde");
  assert.notEqual(heard, vac[12].text);
  assert.ok(A.align(vac[12].text, heard).perfect);
  const merged = compras[4].text.replace("A dónde", "Adónde");
  assert.notEqual(merged, compras[4].text);
  assert.ok(A.align(compras[4].text, merged).perfect);
});

check("keywordCoverage", () => {
  const kws = ["pasaje de ida y vuelta", "en autobús", "aeropuerto"];
  assert.deepEqual(A.keywordCoverage(kws, "Vamos al aeropuerto en autobus"),
    [["en autobús", "aeropuerto"], ["pasaje de ida y vuelta"]]);
  assert.ok(A.keywordCoverage(kws, "tengo un pasaje de vuelta y de ida")[0]
    .includes("pasaje de ida y vuelta"));
  assert.deepEqual(A.keywordCoverage(["almacén", "rebaja"], "el almacen tiene rebajas"),
    [["almacén"], ["rebaja"]]);
  assert.deepEqual(A.keywordCoverage([], "hola"), [[], []]);
  assert.deepEqual(A.keywordCoverage(["abrigo"], ""), [[], ["abrigo"]]);
});

check("isCommand", () => {
  for (const s of ["Otra vez.", "otra vez", "¡Otra vez!", "otra vez por favor",
    "Otra vez, por favor.", "otravez", "Otra bes"]) {
    assert.equal(A.isCommand(s), true, s);
  }
  for (const s of ["otra cosa", "", "Otra vez voy a la tienda", "vez", "¡Hola, Owen! ¿Qué tal?"]) {
    assert.equal(A.isCommand(s), false, s);
  }
  assert.equal(A.isCommand("Ayuda.", "ayuda"), true);
  assert.equal(A.isCommand("otra vez", "ayuda"), false);
});

check("JS-only: tokens Python's int() rejects stay words instead of raising", () => {
  // align.py raises ValueError here ("10²".isdigit() is True, int() fails).
  assert.deepEqual(A.normalizeWords("10² metros"), ["10²", "metros"]);
});

// ---------------------------------------------------------------- summary

const ok = mismatches.length === 0 && failures.length === 0;
console.log(`direct asserts: ${failures.length ? failures.length + " failed" : "all passed"}`);
console.log(ok ? "OK" : "FAILED");
process.exitCode = ok ? 0 : 1;
