// Speech recognition for the browser version: Whisper running in this module
// Web Worker with transformers.js, so the recording never leaves the computer.
//
// Messages in:
//   {type: "load", model: "auto" | "small" | "base", device: "auto" | "webgpu" | "wasm"}
//   {type: "transcribe", id, audio: Float32Array (16 kHz mono)}
// Messages out:
//   {type: "plan", model, repo, device, mb}        which model this computer gets
//   {type: "progress", loaded, total}              while the model downloads / loads
//   {type: "status", text}                         a step of the loading
//   {type: "ready", model, repo, device, warmMs}   ready; warmMs = one dry run
//   {type: "result", id, text, ms}
//   {type: "error", id?, message}
//   {type: "log", text}                            timings, for the console

const TRANSFORMERS_URL =
  "https://cdn.jsdelivr.net/npm/@huggingface/transformers@4.3.2/dist/transformers.min.js";

// Per device: on a graphics card (WebGPU), whisper-small with 4-bit weights
// (MatMulNBits runs on the GPU; 66 MB encoder + 233 MB decoder). Without
// WebGPU, single-threaded WASM is far too slow for small (20+ s a line), so
// whisper-base with 8-bit weights (23 MB + 54 MB).
const PLANS = {
  webgpu: { model: "small", repo: "onnx-community/whisper-small", dtype: { encoder_model: "q4", decoder_model_merged: "q4" }, mb: 300 },
  wasm: { model: "base", repo: "onnx-community/whisper-base", dtype: { encoder_model: "q8", decoder_model_merged: "q8" }, mb: 77 },
};
const OVERRIDE = {
  small: { model: "small", repo: "onnx-community/whisper-small" },
  base: { model: "base", repo: "onnx-community/whisper-base" },
};

// Names in the scripts, as the desktop app primes Whisper (study.NAMES_PROMPT):
// stops "Owen" -> "joven" and "Maine" -> "Mayne".
const PROMPT = "Owen, Trip, Maine, Vermont, Francia. Hoy vendí cinco.";

// Multilingual Whisper (tiny..large-v2) special tokens; checked against the
// model's generation config when it has them.
const TOK = { prev: 50361, sot: 50258, es: 50262, transcribe: 50359, notimestamps: 50363 };

let T = null; // the transformers.js module
let model = null;
let processor = null;
let tokenizer = null;
let initTokens = null;
let loaded = null; // {model, repo, device}
let chain = Promise.resolve(); // one job at a time

const post = (m) => self.postMessage(m);
const log = (text) => post({ type: "log", text: `[${Math.round(performance.now())}] ${text}` });

async function hasWebGPU() {
  try {
    if (!self.navigator || !navigator.gpu) return false;
    const adapter = await navigator.gpu.requestAdapter();
    return !!adapter;
  } catch {
    return false;
  }
}

async function load(which, device) {
  if (!T) {
    post({ type: "status", text: "Loading the speech library…" });
    T = await import(TRANSFORMERS_URL);
    T.env.allowLocalModels = false;
    T.env.useBrowserCache = true;
  }
  const files = {};
  let spec = null;
  const progress = (p) => {
    if (p.status === "progress" && p.file && p.total) {
      files[p.file] = { loaded: p.loaded || 0, total: p.total };
    } else if (p.status === "done" && p.file && files[p.file]) {
      files[p.file].loaded = files[p.file].total;
    } else {
      return;
    }
    let l = 0;
    let t = 0;
    for (const f of Object.values(files)) {
      l += f.loaded;
      t += f.total;
    }
    post({ type: "progress", loaded: l, total: Math.max(t, (spec?.mb || 0) * 1e6) });
  };

  let devices;
  if (device === "webgpu") devices = ["webgpu"];
  else if (device === "wasm") devices = ["wasm"];
  else devices = (await hasWebGPU()) ? ["webgpu", "wasm"] : ["wasm"];

  let lastErr = null;
  for (const dev of devices) {
    try {
      spec = { ...PLANS[dev], ...(OVERRIDE[which] || {}) };
      if (OVERRIDE[which] && which !== PLANS[dev].model) spec.mb = which === "small" ? 250 : 120;
      for (const k of Object.keys(files)) delete files[k];
      post({ type: "plan", model: spec.model, repo: spec.repo, device: dev, mb: spec.mb });
      post({ type: "status", text: `Preparing the speech model (${dev === "webgpu" ? "graphics card" : "processor"})…` });
      processor = await T.AutoProcessor.from_pretrained(spec.repo, { progress_callback: progress });
      tokenizer = processor.tokenizer || (await T.AutoTokenizer.from_pretrained(spec.repo));
      model = await T.WhisperForConditionalGeneration.from_pretrained(spec.repo, {
        dtype: spec.dtype,
        device: dev,
        progress_callback: progress,
      });
      initTokens = buildInitTokens();
      log(`model files loaded for ${dev} at ${Math.round(performance.now())} ms; ${initTokens.length} prompt tokens`);
      loaded = { model: spec.model, repo: spec.repo, device: dev };
      post({ type: "status", text: "Warming up…" });
      const t0 = performance.now();
      const warm = await run(new Float32Array(16000), 4); // compiles / warms up
      log(`warm-up on ${dev}: "${warm}"`);
      const warmMs = Math.round(performance.now() - t0);
      post({ type: "ready", ...loaded, warmMs });
      return;
    } catch (e) {
      lastErr = e;
      log(`${dev} failed: ${e && e.message ? e.message : e}`);
      try { await model?.dispose?.(); } catch { /* ignore */ }
      model = null;
    }
  }
  throw lastErr || new Error("Could not load the speech model.");
}

function buildInitTokens() {
  const gc = model.generation_config || {};
  const tok = { ...TOK };
  if (gc.decoder_start_token_id) tok.sot = gc.decoder_start_token_id;
  if (gc.prev_sot_token_id) tok.prev = gc.prev_sot_token_id;
  if (gc.no_timestamps_token_id) tok.notimestamps = gc.no_timestamps_token_id;
  if (gc.lang_to_id && gc.lang_to_id["<|es|>"]) tok.es = gc.lang_to_id["<|es|>"];
  if (gc.task_to_id && gc.task_to_id.transcribe) tok.transcribe = gc.task_to_id.transcribe;
  let prompt = [];
  try {
    const enc = tokenizer.encode(" " + PROMPT, { add_special_tokens: false });
    prompt = Array.from(enc.input_ids || enc, Number);
  } catch (e) {
    console.warn("[asr] no prompt", e);
  }
  const head = prompt.length ? [tok.prev, ...prompt] : [];
  return [...head, tok.sot, tok.es, tok.transcribe, tok.notimestamps];
}

async function run(audio, maxTokens = 96) {
  const t0 = performance.now();
  const inputs = await processor(audio);
  const t1 = performance.now();
  const out = await model.generate({
    ...inputs,
    decoder_input_ids: initTokens,
    max_new_tokens: maxTokens,
    num_beams: 1,
    do_sample: false,
  });
  const seq = (out.sequences || out).tolist()[0].map(Number);
  const ids = seq.slice(initTokens.length);
  const text = tokenizer.decode(ids, { skip_special_tokens: true }).trim();
  log(`${(audio.length / 16000).toFixed(1)} s audio: features ${Math.round(t1 - t0)} ms, generate ${Math.round(performance.now() - t1)} ms, ${ids.length} tokens`);
  return text;
}

self.onmessage = (e) => {
  const msg = e.data || {};
  if (msg.type === "load") {
    chain = chain.then(() =>
      load(msg.model || "auto", msg.device || "auto").catch((err) =>
        post({ type: "error", message: String(err && err.message ? err.message : err) })
      )
    );
  } else if (msg.type === "transcribe") {
    chain = chain.then(async () => {
      if (!model) {
        post({ type: "error", id: msg.id, message: "The speech model is not loaded." });
        return;
      }
      try {
        const audio = msg.audio instanceof Float32Array ? msg.audio : new Float32Array(msg.audio);
        if (audio.length < 0.3 * 16000) {
          post({ type: "result", id: msg.id, text: "", ms: 0 });
          return;
        }
        const t0 = performance.now();
        const text = await run(audio);
        post({ type: "result", id: msg.id, text, ms: Math.round(performance.now() - t0) });
      } catch (err) {
        post({ type: "error", id: msg.id, message: String(err && err.message ? err.message : err) });
      }
    });
  }
};
