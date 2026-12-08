// Spanish Practice in the browser: the desktop app's conversation (gui.py +
// conversation.py) as a static page. The partner's lines are pre-made MP3s
// (data/manifest.json); your lines are heard with Whisper running in a Web
// Worker (asr-worker.js), so the recording never leaves the computer; scoring
// is align.js, a port of align.py.
import { align, normalizeWords, isCommand } from "./align.js";

// ------------------------------------------------------------------ basics
const $ = (sel, el = document) => el.querySelector(sel);
const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const pct = (x) => `${Math.round((x || 0) * 100)}%`;
const params = new URLSearchParams(location.search);
const FAKE_MIC = params.get("fakemic") === "1"; // test hook: the mic "says" each line's clip

/** Build an element: h("div", {class: "x", title: "y"}, child, "text", ...). Text is never parsed as HTML. */
function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else el.setAttribute(k, v === true ? "" : String(v));
  }
  for (const c of kids.flat(Infinity)) {
    if (c === null || c === undefined || c === false || c === "") continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

// Same numbers as study.py
const CUE_WORDS = 3;
const END_SILENCE = 1.5; // base seconds of silence that end your turn
const PAUSE_PER_WORD = 0.075; // longer lines get a longer pause allowance ...
const MAX_PAUSE = 3.0; // ... up to this many seconds
const HINT_AFTER = 4.0; // seconds of silence before a hint (cue and blank levels)
const MAX_WAIT = 25.0; // nobody spoke: pause and ask
const DEVIATE = 0.2; // exam: chance the partner rewords a line

const words = (t) => String(t || "").trim().split(/\s+/).filter(Boolean);
function firstWords(text, k) {
  const w = words(text);
  return w.slice(0, k).join(" ") + (k < w.length ? " …" : "");
}
function cueCount(text) {
  return Math.max(1, Math.min(CUE_WORDS, words(text).length - 1));
}
function pauseFor(target) {
  return Math.min(MAX_PAUSE, END_SILENCE + PAUSE_PER_WORD * words(target).length);
}

class Interrupt extends Error {
  constructor(cmd) {
    super(cmd);
    this.cmd = cmd;
  }
}
class StopRun extends Error {}

// ------------------------------------------------------------------ settings
const SETTINGS_KEY = "spanishPractice.settings.v1";
const DEFAULTS = {
  script: "las-vacaciones", role: "A", level: "cue", from: "", to: "", speed: 1.0,
  leniency: "memorization", showEn: true, micId: "", micLabel: "",
};
const S = (() => {
  try {
    return { ...DEFAULTS, ...JSON.parse(localStorage.getItem(SETTINGS_KEY) || "{}") };
  } catch {
    return { ...DEFAULTS };
  }
})();
function saveSettings() {
  try {
    localStorage.setItem(SETTINGS_KEY, JSON.stringify(S));
  } catch { /* private window: settings just are not remembered */ }
}

// ------------------------------------------------------------------ progress
// { "<slug>|<n>|<text>": [{t, a, f, h, s}] }: time, accuracy, first try of a
// run, hint used, skipped. The line text is part of the key, so a line that
// is reworded in the script starts a fresh history.
const PROGRESS_KEY = "spanishPractice.progress.v1";
const Progress = {
  data: null,
  load() {
    if (this.data) return this.data;
    try {
      this.data = JSON.parse(localStorage.getItem(PROGRESS_KEY) || "{}") || {};
    } catch {
      this.data = {};
    }
    return this.data;
  },
  key: (slug, n, text) => `${slug}|${n}|${text}`,
  add(slug, n, text, att, first) {
    const d = this.load();
    const k = this.key(slug, n, text);
    const list = (d[k] = d[k] || []);
    list.push({ t: Date.now(), a: Math.round(att.accuracy * 1000) / 1000, f: first ? 1 : 0, h: att.hint ? 1 : 0, s: att.skipped ? 1 : 0 });
    if (list.length > 80) list.splice(0, list.length - 80);
    try {
      localStorage.setItem(PROGRESS_KEY, JSON.stringify(d));
    } catch { /* storage full or blocked: keep it for this visit */ }
  },
  get(slug, n, text) {
    return this.load()[this.key(slug, n, text)] || [];
  },
};

// ------------------------------------------------------------------ data
let MANIFEST = null;
const dataURL = (p) => new URL(`data/${p}`, location.href).href;
const NAMES = { A: "Trip", B: "Owen" };
const other = (role) => (role === "A" ? "B" : "A");
const partnerName = () => NAMES[other(S.role)];
const scriptBySlug = (slug) => MANIFEST?.scripts.find((s) => s.slug === slug);

// ------------------------------------------------------------------ speech model (worker)
// auto: whisper-small (4-bit) on a graphics card, whisper-base (8-bit) without WebGPU
const ASR_MODEL = params.get("asr") || "auto"; // auto | small | base
const ASR_DEVICE = params.get("device") || "auto"; // auto | webgpu | wasm

class ASRClient {
  constructor() {
    this.worker = new Worker(new URL("./asr-worker.js", import.meta.url), { type: "module" });
    this.jobs = new Map();
    this.logs = [];
    this.seq = 0;
    this.ready = false;
    this.info = null;
    this.onProgress = () => {};
    this.onPlan = () => {};
    this.onStatus = () => {};
    this.worker.onmessage = (e) => this.message(e.data);
    this.worker.onerror = (e) => {
      const err = new Error(e.message || "The speech worker failed to start.");
      this.loadReject?.(err);
      for (const j of this.jobs.values()) j.reject(err);
      this.jobs.clear();
    };
  }
  message(m) {
    if (m.type === "progress") this.onProgress(m);
    else if (m.type === "plan") this.onPlan(m);
    else if (m.type === "log") {
      this.logs.push(m.text);
      console.info(`[asr] ${m.text}`);
    }
    else if (m.type === "status") {
      this.logs.push(`status: ${m.text}`);
      this.onStatus(m.text);
    }
    else if (m.type === "ready") {
      this.ready = true;
      this.info = m;
      this.loadResolve?.(m);
    } else if (m.type === "result") {
      const j = this.jobs.get(m.id);
      this.jobs.delete(m.id);
      j?.resolve(m);
    } else if (m.type === "error") {
      if (m.id && this.jobs.has(m.id)) {
        const j = this.jobs.get(m.id);
        this.jobs.delete(m.id);
        j.reject(new Error(m.message));
      } else {
        this.loadReject?.(new Error(m.message));
      }
    }
  }
  load(model, device) {
    const p = new Promise((resolve, reject) => {
      this.loadResolve = resolve;
      this.loadReject = reject;
    });
    this.worker.postMessage({ type: "load", model, device });
    return p;
  }
  transcribe(audio) {
    const id = ++this.seq;
    return new Promise((resolve, reject) => {
      this.jobs.set(id, { resolve, reject });
      this.worker.postMessage({ type: "transcribe", id, audio }, [audio.buffer]);
    });
  }
}

async function modelCached(repo, device) {
  try {
    if (!("caches" in self)) return false;
    const c = await caches.open("transformers-cache");
    const file = device === "webgpu" ? "decoder_model_merged_q4.onnx" : "decoder_model_merged_quantized.onnx";
    return !!(await c.match(`https://huggingface.co/${repo}/resolve/main/onnx/${file}`));
  } catch {
    return false;
  }
}

// ------------------------------------------------------------------ microphone
async function to16k(audio, rate) {
  if (rate === 16000) return audio.slice();
  const len = Math.max(1, Math.ceil((audio.length * 16000) / rate));
  const oc = new OfflineAudioContext(1, len, 16000);
  const buf = oc.createBuffer(1, audio.length, rate);
  buf.copyToChannel(audio, 0);
  const src = oc.createBufferSource();
  src.buffer = buf;
  src.connect(oc.destination);
  src.start();
  const out = await oc.startRendering();
  return out.getChannelData(0).slice();
}

class Mic {
  constructor() {
    this.ctx = null;
    this.stream = null;
    this.deviceId = null;
    this.handler = null;
    this.muted = false;
    this.floor = -65; // running estimate of the room's noise level (dBFS)
    this.usedFallback = false;
  }
  async open(deviceId) {
    if (this.stream && this.deviceId === deviceId && this.stream.getAudioTracks().some((t) => t.readyState === "live")) {
      await this.ctx.resume();
      return;
    }
    this.close();
    const audio = { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 };
    this.usedFallback = false;
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: deviceId ? { ...audio, deviceId: { exact: deviceId } } : audio });
    } catch (e) {
      if (!deviceId || !["OverconstrainedError", "NotFoundError", "NotReadableError"].includes(e.name)) throw e;
      stream = await navigator.mediaDevices.getUserMedia({ audio });
      this.usedFallback = true;
    }
    this.stream = stream;
    this.deviceId = deviceId;
    if (!this.ctx) this.ctx = new AudioContext();
    await this.ctx.resume();
    if (!this.workletReady) {
      await this.ctx.audioWorklet.addModule(new URL("./mic-worklet.js", import.meta.url));
      this.workletReady = true;
    }
    this.src = this.ctx.createMediaStreamSource(stream);
    this.node = new AudioWorkletNode(this.ctx, "mic-capture");
    this.sink = this.ctx.createGain();
    this.sink.gain.value = 0;
    this.src.connect(this.node);
    this.node.connect(this.sink);
    this.sink.connect(this.ctx.destination);
    this.node.port.onmessage = (e) => {
      if (!this.muted && this.handler) this.handler(e.data);
    };
  }
  close() {
    try {
      this.src?.disconnect();
      this.node?.disconnect();
      this.sink?.disconnect();
    } catch { /* already gone */ }
    if (this.node) this.node.port.onmessage = null;
    this.stream?.getTracks().forEach((t) => t.stop());
    this.stream = this.src = this.node = this.sink = null;
  }
  get label() {
    return this.stream?.getAudioTracks()[0]?.label || "";
  }
  // Never listen while a clip plays, so the mic cannot take the partner's
  // voice for your answer.
  mute() {
    this.muted = true;
  }
  unmute() {
    this.muted = false;
  }

  /** Wait for one spoken turn (like audio.Listener in the desktop app).
   *  Resolves {audio, rate, hesitation, duration, stalled}, or null if nobody spoke. */
  listen({ endSilence, stall, maxWait = MAX_WAIT, maxLen = 30, onStall, onLevel }) {
    const sr = this.ctx.sampleRate;
    const CH = Math.max(128, Math.round(sr * 0.032));
    const onsetChunks = Math.ceil((0.1 * sr) / CH);
    const preMax = Math.ceil((0.3 * sr) / CH) + onsetChunks;
    const sec = (x) => x / sr;
    let consumed = 0, run = 0, stalled = false, onset = null, lastVoiced = 0, silence = 0, n = 0, done = false;
    let pre = [];
    let rec = [];
    let resolveFn;
    const promise = new Promise((r) => (resolveFn = r));
    const finish = (result) => {
      if (done) return;
      done = true;
      if (this.handler === handler) this.handler = null;
      resolveFn(result);
    };
    const end = () => {
      const total = rec.reduce((a, c) => a + c.length, 0);
      const audio = new Float32Array(total);
      let o = 0;
      for (const c of rec) {
        audio.set(c, o);
        o += c.length;
      }
      const tail = consumed - lastVoiced - Math.round(0.2 * sr); // keep a short tail for Whisper
      const trimmed = tail > 0 && tail < audio.length ? audio.subarray(0, audio.length - tail) : audio;
      finish({ audio: trimmed, rate: sr, hesitation: sec(onset), duration: sec(lastVoiced - onset), stalled });
    };
    const handler = (chunk) => {
      if (done) return;
      const start = consumed;
      consumed += chunk.length;
      let sum = 0;
      for (let i = 0; i < chunk.length; i++) sum += chunk[i] * chunk[i];
      const rms = Math.sqrt(sum / chunk.length);
      const db = 20 * Math.log10(rms + 1e-9);
      if (++n % 2 === 0) onLevel?.(rms);
      const speech = db > Math.max(this.floor + 12, -50);
      const still = db > Math.max(this.floor + 6, -56);
      if (onset === null) {
        if (!speech) {
          // learn the room: drop fast to quiet, rise slowly with steady noise
          this.floor = db < this.floor ? 0.7 * this.floor + 0.3 * db : 0.98 * this.floor + 0.02 * db;
          this.floor = Math.min(-35, Math.max(-85, this.floor));
        }
        pre.push(chunk);
        if (pre.length > preMax) pre.shift();
        run = speech ? run + 1 : 0;
        if (run >= onsetChunks) {
          onset = start - (run - 1) * CH;
          lastVoiced = consumed;
          rec = pre;
          pre = [];
          return;
        }
        // only stall when no speech run is under way
        if (!stalled && run === 0 && sec(consumed) >= stall) {
          stalled = true;
          onStall?.();
        }
        if (sec(consumed) >= maxWait) finish(null);
        return;
      }
      rec.push(chunk);
      if (still) {
        silence = 0;
        if (speech) lastVoiced = consumed;
      } else {
        silence += chunk.length;
      }
      if (sec(silence) >= endSilence || sec(consumed - onset) >= maxLen) end();
    };
    this.handler = handler;
    return {
      promise,
      // Continue pressed while you talk: check what you said now
      finishNow: () => (onset === null ? finish(null) : end()),
      cancel: () => finish(undefined),
    };
  }
}

// ------------------------------------------------------------------ clips
class Player {
  constructor() {
    this.audio = null;
  }
  play(url, rate = 1) {
    this.stop();
    const a = new Audio();
    this.audio = a;
    a.preservesPitch = true;
    a.mozPreservesPitch = true;
    a.webkitPreservesPitch = true;
    a.defaultPlaybackRate = rate;
    a.src = url;
    a.playbackRate = rate;
    return new Promise((resolve, reject) => {
      a.onended = () => resolve();
      a.onerror = () => reject(new Error(`Could not play ${url}`));
      a.play().catch(reject);
    });
  }
  stop() {
    const a = this.audio;
    if (!a) return;
    a.onended = a.onerror = null;
    a.pause();
    this.audio = null;
  }
}
function prefetch(urls) {
  // warm the browser cache so his next line starts without a gap
  (async () => {
    for (const u of urls) {
      try {
        await fetch(u);
      } catch { /* offline: played on demand */ }
    }
  })();
}

// ------------------------------------------------------------------ the conversation engine
const asr = new ASRClient();
const mic = new Mic();
const player = new Player();
let engine = null;

class Engine {
  constructor(cfg) {
    this.cfg = cfg; // {mode: "script"|"lines", slug, role, level, from, to, lines}
    this.items = [];
    this.attempts = {};
    this.hintWords = {};
    this.hintFlag = {};
    this.paused = false;
    this.pauseReason = "";
    this.state = "idle";
    this.cur = 0;
    this.queue = [];
    this.waker = null; // rejects the step under way when a control arrives
    this.cmdWaiter = null; // resolves a wait for the next control (paused)
    this.listening = null;
    this.running = true; // until run() ends
  }

  get exam() {
    return this.cfg.level === "exam";
  }
  get liveScores() {
    return !this.exam; // exam run: scores only at the end, like the desktop app
  }
  kind(i) {
    return this.items[i]?.kind ?? null;
  }
  prevIndex(i, kinds, inclusive = false) {
    for (let j = inclusive ? i : i - 1; j >= 0; j--) if (kinds.includes(this.items[j].kind)) return j;
    return null;
  }
  nextIndex(i, kinds) {
    for (let j = Math.max(i, 0); j < this.items.length; j++) if (kinds.includes(this.items[j].kind)) return j;
    return null;
  }

  // -------------------------------------------------------------- the script
  build() {
    const cfg = this.cfg;
    const items = [];
    const partnerItem = (t, slug, allowVariant) => {
      let text = t.text, audio = t.partner, off = false;
      if (allowVariant && this.exam && t.variants?.length && Math.random() < DEVIATE) {
        const v = t.variants[Math.floor(Math.random() * t.variants.length)];
        text = v.text;
        audio = v.audio;
        off = true;
      }
      return { kind: "partner", slug, turn: t, text, audio, who: NAMES[t.speaker], off };
    };
    if (cfg.mode === "script") {
      const sc = scriptBySlug(cfg.slug);
      const turns = sc.turns;
      const lo = cfg.from || turns[0].n;
      const hi = cfg.to || turns[turns.length - 1].n;
      const picked = turns.filter((t) => t.n >= lo && t.n <= hi);
      if (picked.length && picked[0].speaker === cfg.role) {
        const before = turns.filter((t) => t.n < picked[0].n && t.speaker !== cfg.role);
        if (before.length) picked.unshift(before[before.length - 1]); // start on your line: add the cue
      }
      let section = null;
      for (const t of picked) {
        if (t.section && t.section !== section) {
          section = t.section;
          const [head, ...rest] = section.split(" | ");
          items.push({ kind: "label", slug: sc.slug, text: head, sub: rest.join(" | ") });
        }
        if (t.speaker === cfg.role) items.push({ kind: "me", slug: sc.slug, turn: t, who: "You" });
        else items.push(partnerItem(t, sc.slug, true));
      }
    } else {
      for (const [slug, n] of cfg.lines) {
        const sc = scriptBySlug(slug);
        const t = sc?.turns.find((x) => x.n === n);
        if (!t) continue;
        items.push({ kind: "label", slug, text: `${sc.title} · line ${n}`, sub: "" });
        const prev = sc.turns.filter((x) => x.n < n && x.speaker !== t.speaker);
        if (prev.length) items.push(partnerItem(prev[prev.length - 1], slug, false));
        items.push({ kind: "me", slug, turn: t, who: "You" });
      }
    }
    this.items = items;
  }

  // -------------------------------------------------------------- controls
  /** A control from a button or key. Handled now (hint, continue while you
   *  talk) or handed to the step under way, which stops and handle()s it. */
  send(cmd) {
    if (!this.running) return;
    if (cmd === "pause" && this.state === "paused") cmd = "resume";
    if (cmd === "hint") return this.showHint();
    if (cmd === "continue" && this.state === "listening") {
      this.listening?.finishNow();
      return;
    }
    if (this.cmdWaiter) {
      const w = this.cmdWaiter;
      this.cmdWaiter = null;
      w(cmd);
      return;
    }
    if (cmd === "continue" && this.state !== "speaking") return;
    if (cmd === "resume") return;
    if (cmd === "stop") UI.status("loading", "Stopping…");
    if (this.waker) {
      const w = this.waker;
      this.waker = null;
      w(cmd);
      return;
    }
    this.queue.push(cmd); // checked at the next step (e.g. after "Checking…")
  }
  poll() {
    if (this.queue.length) throw new Interrupt(this.queue.shift());
  }
  /** Run a step that a control may cut short. */
  async guard(promise) {
    this.poll();
    try {
      return await new Promise((resolve, reject) => {
        this.waker = (cmd) => reject(new Interrupt(cmd));
        promise.then(resolve, reject);
      });
    } finally {
      this.waker = null;
    }
  }
  waitCommand() {
    if (this.queue.length) return Promise.resolve(this.queue.shift());
    return new Promise((resolve) => (this.cmdWaiter = resolve));
  }
  async waitIfPaused() {
    while (this.paused) {
      this.status("paused", this.pauseReason || "Paused. Press Resume (Space) to go on.");
      const cmd = await this.waitCommand();
      this.paused = false;
      if (!["pause", "resume", "continue"].includes(cmd)) throw new Interrupt(cmd);
    }
    this.pauseReason = "";
  }

  status(state, text, extra = {}) {
    this.state = state;
    UI.status(state, text, extra);
  }

  // -------------------------------------------------------------- run
  async run() {
    this.running = true;
    try {
      this.build();
      if (!this.items.some((it) => it.kind === "me")) {
        UI.note("There are no lines of yours in that range.");
        throw new StopRun();
      }
      UI.setupRows(this);
      prefetch(this.items.filter((it) => it.kind === "partner").map((it) => dataURL(it.audio)));
      this.status("loading", "Opening the microphone…");
      try {
        await mic.open(S.micId || null);
      } catch (e) {
        UI.note(micErrorText(e));
        this.status("idle", "The microphone is not available");
        throw new StopRun();
      }
      UI.micOpened();
      await this.loop();
    } catch (e) {
      if (!(e instanceof StopRun)) {
        console.error(e);
        UI.note(`Something went wrong: ${e.message || e}`);
      }
    } finally {
      this.running = false;
      this.listening?.cancel();
      player.stop();
      mic.unmute();
      this.finish();
      UI.finished(this);
    }
  }

  async loop() {
    let i = 0;
    while (i < this.items.length) {
      this.cur = i;
      try {
        await this.waitIfPaused();
        const it = this.items[i];
        UI.setCurrent(i);
        if (it.kind === "label") {
          i += 1;
        } else if (it.kind === "partner") {
          UI.row(i, { state: "speaking" });
          await this.say(dataURL(it.audio), i, it.who, true);
          UI.row(i, { state: "said" });
          i += 1;
        } else {
          i = await this.myTurn(i);
        }
      } catch (e) {
        if (!(e instanceof Interrupt)) throw e;
        const k = this.kind(i);
        if (k === "me") UI.row(i, { state: "pending" }); // this try was cut off
        if (k === "partner") UI.row(i, { state: e.cmd === "continue" ? "said" : "pending" });
        i = await this.handle(e.cmd, i);
      }
    }
    UI.setCurrent(null);
  }

  /** Where to go next after control `cmd` arrived while at item i (as conversation.py). */
  async handle(cmd, i) {
    if (cmd === "stop") throw new StopRun();
    if (cmd === "pause") {
      this.paused = true;
      return i;
    }
    this.paused = false;
    if (cmd === "restart") {
      UI.resetRows();
      return 0;
    }
    if (cmd === "otra_vez") {
      const p = this.prevIndex(i, ["partner"], true);
      return p ?? i;
    }
    if (cmd === "retry") {
      const m = this.kind(i) === "me" ? i : this.prevIndex(i, ["me"]);
      return m ?? i;
    }
    if (cmd === "back") {
      const m = this.prevIndex(i, ["me"]); // your previous line
      if (m === null) {
        const p = this.prevIndex(i, ["partner"], this.kind(i) === "partner");
        return p ?? 0; // nothing before: replay this cue
      }
      const p = this.prevIndex(m, ["partner"]);
      return p ?? m;
    }
    if (cmd === "skip" || cmd === "continue") {
      if (this.kind(i) === "me" && cmd === "skip") this.recordSkip(i);
      return i + 1;
    }
    if (cmd === "hear") {
      const m = this.kind(i) === "me" ? i : this.nextIndex(i, ["me"]) ?? this.prevIndex(i, ["me"]);
      if (m !== null) {
        try {
          await this.say(dataURL(this.items[m].turn.me), m, "line", false);
        } catch (e) {
          if (e instanceof Interrupt) return this.handle(e.cmd, i);
          throw e;
        }
      }
      return i;
    }
    return i;
  }

  // -------------------------------------------------------------- audio
  async say(url, row, who, partner) {
    this.status("speaking", null, { who, row });
    mic.mute();
    try {
      const rate = partner ? S.speed : 1; // the speed slider is read for each line
      await this.guard(
        player.play(url, rate).catch((e) => {
          console.warn(e);
          UI.note("Could not play this line's sound; carrying on.");
          return sleep(1200);
        })
      );
    } finally {
      player.stop();
      await sleep(200); // the tail of the playback is not heard
      mic.unmute();
    }
  }

  async listen(i, target) {
    this.status("listening", null, { row: i });
    const l = mic.listen({
      endSilence: pauseFor(target),
      stall: HINT_AFTER,
      onStall: () => this.autoHint(i),
      onLevel: (v) => UI.level(v),
    });
    this.listening = l;
    document.dispatchEvent(new CustomEvent("sp:listening", { detail: { i, item: this.items[i] } }));
    try {
      return await this.guard(l.promise);
    } catch (e) {
      l.cancel();
      throw e;
    } finally {
      this.listening = null;
      UI.level(0);
    }
  }

  // -------------------------------------------------------------- hints
  hintTarget() {
    return this.kind(this.cur) === "me" ? this.cur : this.nextIndex(this.cur, ["me"]);
  }
  showHint(i = null) {
    i = i ?? this.hintTarget();
    if (i === null || i === undefined) return;
    if (this.exam) {
      UI.note("No hints in an exam run.");
      return;
    }
    const line = this.items[i].turn.text;
    let base = this.cfg.level === "cue" ? cueCount(line) : 0;
    if (this.cfg.level === "readalong") base = words(line).length;
    const k = (this.hintWords[i] ?? base) + CUE_WORDS;
    this.hintWords[i] = k;
    this.hintFlag[i] = true;
    UI.row(i, { hint: firstWords(line, k) });
  }
  autoHint(i) {
    if ((this.cfg.level === "cue" || this.cfg.level === "blank") && i === this.cur) this.showHint(i);
  }

  // -------------------------------------------------------------- your turn
  async myTurn(i) {
    const it = this.items[i];
    const target = it.turn.text;
    this.hintFlag[i] = false;
    UI.row(i, { state: "listening", result: null });
    const utt = await this.listen(i, target);
    if (!utt) {
      UI.row(i, { state: "waiting" });
      this.paused = true;
      this.pauseReason = "I didn't hear anything. Press Resume (Space) to try again, Skip to move on, or Hint.";
      return i;
    }
    this.status("thinking", "Checking…", { row: i });
    UI.row(i, { state: "checking" });
    const audio16 = await to16k(utt.audio, utt.rate);
    let heard = "";
    try {
      heard = (await asr.transcribe(audio16)).text || "";
    } catch (e) {
      console.error(e);
      UI.note(`The speech model failed on that line (${e.message}). Try again.`);
      UI.row(i, { state: "pending" });
      this.paused = true;
      this.pauseReason = "Press Resume (Space) to try that line again.";
      return i;
    }
    if (FAKE_MIC && window.__fakeMic?.heard?.length) heard = window.__fakeMic.heard.shift();
    if (heard && isCommand(heard, "otra vez")) {
      UI.note(`“${heard}”: repeating`);
      throw new Interrupt("otra_vez");
    }
    const res = align(target, heard, S.leniency);
    const nWords = normalizeWords(heard).length;
    const att = {
      heard, accuracy: res.accuracy, perfect: res.perfect, ops: res.ops, hint: !!this.hintFlag[i],
      skipped: false, hes: utt.hesitation, wpm: utt.duration > 0.2 ? (nWords / utt.duration) * 60 : 0,
    };
    this.record(i, att);
    return i + 1;
  }
  record(i, att) {
    const it = this.items[i];
    const list = (this.attempts[i] = this.attempts[i] || []);
    list.push(att);
    Progress.add(it.slug, it.turn.n, it.turn.text, att, list.length === 1);
    UI.row(i, { state: "done", result: att, tries: list.length });
  }
  recordSkip(i) {
    this.record(i, {
      heard: "", accuracy: 0, perfect: false, ops: [], hint: !!this.hintFlag[i], skipped: true, hes: 0, wpm: 0,
    });
  }

  // -------------------------------------------------------------- the end
  finish() {
    const rows = [];
    for (const k of Object.keys(this.attempts).map(Number).sort((a, b) => a - b)) {
      const it = this.items[k];
      const atts = this.attempts[k];
      const first = atts[0], last = atts[atts.length - 1];
      rows.push({
        i: k, slug: it.slug, n: it.turn.n, text: it.turn.text, en: it.turn.en, attempts: atts,
        first: first.accuracy, final: last.accuracy, tries: atts.length,
        hint: atts.some((a) => a.hint), skipped: last.skipped, firstSkipped: first.skipped,
      });
    }
    let totals = null;
    if (rows.length) {
      const n = rows.length;
      const spoken = rows.map((r) => r.attempts[0]).filter((a) => !a.skipped);
      totals = {
        lines: n,
        firstPerfect: rows.filter((r) => r.first >= 0.999).length,
        finalPerfect: rows.filter((r) => r.final >= 0.999).length,
        firstAvg: rows.reduce((a, r) => a + r.first, 0) / n,
        finalAvg: rows.reduce((a, r) => a + r.final, 0) / n,
        hints: rows.filter((r) => r.hint).length,
        skipped: rows.filter((r) => r.skipped).length,
        hes: spoken.length ? spoken.reduce((a, x) => a + x.hes, 0) / spoken.length : 0,
        wpm: spoken.length ? spoken.reduce((a, x) => a + x.wpm, 0) / spoken.length : 0,
        offScript: this.items.filter((it) => it.kind === "partner" && it.off).map((it) => it.turn.n),
      };
    }
    this.summary = { rows, totals };
  }
}

function micErrorText(e) {
  const name = e && e.name;
  if (name === "NotAllowedError" || name === "SecurityError")
    return "The microphone is blocked. Click the microphone or lock icon at the left of the address bar, choose Allow, then press Start again.";
  if (name === "NotFoundError") return "No microphone found. Plug in your headset, then press Start again.";
  if (name === "NotReadableError") return "The microphone is busy in another program (Zoom, Teams…). Close it there, then press Start again.";
  return `The microphone could not be opened (${(e && e.message) || e}).`;
}

// ------------------------------------------------------------------ UI
const UI = {
  rows: [], // per item: {state, result, tries, hint}
  current: null,
  eng: null,

  tab(name) {
    for (const b of $$(".tabs button")) b.setAttribute("aria-selected", String(b.dataset.tab === name));
    for (const t of ["conv", "review", "progress"]) $(`#tab-${t}`).hidden = t !== name;
    if (name === "progress") this.renderProgress();
  },

  status(state, text, extra = {}) {
    const who = extra.who;
    const defaults = {
      idle: "Ready when you are",
      loading: "Getting ready…",
      speaking: who === "line" ? "Your line, read for you…" : `Your partner (${who || partnerName()}) is speaking…`,
      listening: "Listening… say your line",
      thinking: "Checking…",
      paused: "Paused",
      waiting: "Waiting for you",
      done: "Finished",
    };
    $("#status").textContent = text || defaults[state] || "";
    $("#dot").className = `dot ${state}`;
    $("#btn-pause").replaceChildren(state === "paused" ? "▶ Resume" : "⏸ Pause", h("kbd", null, "Space"));
    if (state !== "listening") this.level(0);
  },
  note(text) {
    const el = $("#note");
    el.textContent = text;
    clearTimeout(this._noteT);
    if (text) this._noteT = setTimeout(() => el.textContent === text && (el.textContent = ""), 9000);
  },
  level(v) {
    const w = v > 0 ? Math.min(1, Math.sqrt(v / 0.12)) : 0;
    $("#meter-bar").style.width = `${Math.round(w * 100)}%`;
  },

  setupRows(eng) {
    this.eng = eng;
    this.current = null;
    this.rows = eng.items.map(() => ({ state: "pending", result: null, tries: 0, hint: null }));
    $("#welcome").hidden = true;
    const box = $("#rows");
    box.hidden = false;
    box.replaceChildren(...eng.items.map((_, i) => h("div", { class: "row", id: `row-${i}` })));
    eng.items.forEach((_, i) => this.renderRow(i));
    $("#script-view").scrollTop = 0;
  },
  resetRows() {
    for (const r of this.rows) Object.assign(r, { state: "pending", result: null, tries: 0, hint: null });
    this.renderAll();
  },
  row(i, upd) {
    const r = this.rows[i];
    if (!r) return;
    Object.assign(r, upd);
    this.renderRow(i);
    if (i === this.current) this.scrollTo(i);
  },
  renderAll() {
    this.rows.forEach((_, i) => this.renderRow(i));
  },
  en(text, approx = false) {
    if (!text || !S.showEn) return null;
    return h("div", { class: "en" }, approx ? "≈ " : "", text);
  },
  /** The word-by-word comparison, coloured like the desktop app. */
  diff(ops) {
    const out = [];
    for (const o of ops) {
      if (out.length) out.push(" ");
      if (o.kind === "ok") out.push(h("span", { class: "w-ok" }, o.target));
      else if (o.kind === "soft")
        out.push(h("span", { class: "w-soft", title: `${o.soft_kind || "close"}: heard “${o.heard}”` }, o.target));
      else if (o.kind === "missing") out.push(h("span", { class: "w-missing" }, `[${o.target}]`));
      else if (o.kind === "sub") out.push(h("span", { class: "w-sub" }, o.target), " ", h("span", { class: "w-subheard" }, `→ ${o.heard}`));
      else out.push(h("span", { class: "w-extra" }, `+${o.heard}`));
    }
    return out;
  },
  chip(cls, text) {
    return h("span", { class: `chip ${cls}` }, text);
  },
  renderRow(i) {
    const el = $(`#row-${i}`);
    const it = this.eng?.items[i];
    if (!el || !it) return;
    const r = this.rows[i];
    el.className = `row ${it.kind}${i === this.current ? " current" : ""}`;
    if (it.kind === "label") {
      el.replaceChildren(...[it.text, it.sub ? h("span", { class: "sub" }, it.sub) : null].filter(Boolean));
      return;
    }
    if (it.kind === "partner") {
      el.replaceChildren(...[
        h("div", { class: "who" }, it.who.toUpperCase(),
          it.off ? this.chip("meta", "· off-script") : null,
          r.state === "speaking" ? this.chip("speak", "● speaking") : null),
        h("div", { class: "line" }, it.text),
        r.state === "said" ? this.en(it.turn.en, it.off) : null,
      ].filter(Boolean));
      return;
    }
    // your line
    const res = r.result;
    const live = this.eng.liveScores;
    const who = h("div", { class: "who" }, "YOU");
    if (r.state === "listening") who.append(this.chip("listen", "● your turn"));
    else if (r.state === "checking") who.append(this.chip("meta", "checking…"));
    else if (r.state === "waiting") who.append(this.chip("listen", "● waiting for you"));
    else if (res) {
      if (res.skipped) who.append(this.chip("badc", "skipped"));
      else if (!live) who.append(this.chip("meta", "✓ said"));
      else if (res.perfect) who.append(this.chip("okc", `✓ ${pct(res.accuracy)}`));
      else who.append(this.chip("badc", `✗ ${pct(res.accuracy)}`));
      if (r.tries > 1) who.append(this.chip("meta", `· try ${r.tries}`));
      if (res.hint && !res.skipped) who.append(this.chip("meta", "· hint"));
    }
    const parts = [who];
    const lv = this.eng.cfg.level;
    if (res && !res.skipped && live) {
      parts.push(h("div", { class: "line" }, res.ops.length ? this.diff(res.ops) : it.turn.text));
      parts.push(this.en(it.turn.en));
      if (!res.perfect) parts.push(h("div", { class: "heard" }, `heard: “${res.heard}”`));
    } else if (res && res.skipped) {
      parts.push(h("div", { class: "line hidden" }, it.turn.text), this.en(it.turn.en));
    } else {
      if (lv === "blank" || lv === "exam") parts.push(h("div", { class: "line hidden" }, "(your line)"));
      else if (lv === "cue") parts.push(h("div", { class: "line cue" }, firstWords(it.turn.text, cueCount(it.turn.text))));
      else parts.push(h("div", { class: "line cue" }, it.turn.text));
      if (res) parts.push(this.en(it.turn.en)); // exam: said, scores at the end
    }
    if (r.hint && (!res || r.state === "listening")) parts.push(h("div", { class: "hintline" }, `Hint: ${r.hint}`));
    el.replaceChildren(...parts.filter(Boolean));
  },
  setCurrent(i) {
    const prev = this.current;
    this.current = i;
    if (prev !== null && prev !== undefined) $(`#row-${prev}`)?.classList.remove("current");
    if (i === null || i === undefined || !this.eng) {
      $("#counter").textContent = "";
      return;
    }
    $(`#row-${i}`)?.classList.add("current");
    this.scrollTo(i);
    const mine = this.eng.items.map((it, j) => (it.kind === "me" ? j : -1)).filter((j) => j >= 0);
    const upto = mine.filter((j) => j <= i).length;
    $("#counter").textContent = `your line ${Math.max(upto, 1)} of ${mine.length}`;
  },
  scrollTo(i) {
    const el = $(`#row-${i}`);
    const view = $("#script-view");
    if (!el || !view) return;
    const top = el.offsetTop;
    if (top < view.scrollTop + 20 || top + el.offsetHeight > view.scrollTop + view.clientHeight - 20) {
      view.scrollTo({ top: Math.max(0, top - view.clientHeight / 3), behavior: "smooth" });
    }
  },

  running(on) {
    for (const b of $$("#controls button")) b.disabled = !on;
    for (const el of $$(".setup")) el.disabled = on;
    this.updateStart();
    $("#rev-missed").disabled = on || !this.missedLines().length;
    $("#rev-again").disabled = on || !this.lastSummary;
  },
  updateStart() {
    const can = !!(MANIFEST && asr.ready && !(engine && engine.running));
    for (const b of [$("#start-side"), $("#start-main")]) b.disabled = !can;
  },
  micOpened() {
    refreshMics();
    if (mic.usedFallback) this.note("The chosen microphone is not connected: using the default microphone.");
  },

  finished(eng) {
    this.setCurrent(null);
    const sum = eng.summary || { rows: [], totals: null };
    if (sum.rows.length) this.lastSummary = { ...sum, cfg: eng.cfg };
    this.status(sum.rows.length ? "done" : "idle", sum.rows.length ? "Finished. Your review is ready." : null);
    this.running(false);
    if (sum.rows.length) {
      this.renderReview();
      setTimeout(() => {
        if (!(engine && engine.running)) this.tab("review");
      }, 900);
    }
  },

  // -------------------------------------------------------------- review
  missedLines() {
    return (this.lastSummary?.rows || []).filter((r) => r.first < 0.999).map((r) => [r.slug, r.n]);
  },
  renderReview() {
    const s = this.lastSummary;
    const tb = $("#rev-table tbody");
    if (!s || !s.rows.length) {
      $("#rev-big").textContent = "No lines scored.";
      $("#rev-small").textContent = "";
      tb.replaceChildren();
      return;
    }
    const t = s.totals;
    $("#rev-big").textContent = `${t.firstPerfect}/${t.lines} perfect on the first try   ·   ${t.finalPerfect}/${t.lines} by the end`;
    const bits = [
      `first-try average ${pct(t.firstAvg)}`, `hints ${t.hints}`, `skipped ${t.skipped}`,
      `average pause before speaking ${t.hes.toFixed(1)} s`, `${Math.round(t.wpm)} words/min`,
    ];
    if (t.offScript.length) bits.push(`partner reworded lines ${t.offScript.join(", ")}`);
    $("#rev-small").textContent = bits.join("  ·  ");
    tb.replaceChildren(
      ...s.rows.map((r, k) =>
        h("tr", { "data-k": k },
          h("td", null, r.n),
          h("td", { class: r.first >= 0.999 ? "good" : "badv" }, r.firstSkipped ? "skipped" : pct(r.first)),
          h("td", { class: r.final >= 0.999 ? (r.first >= 0.999 ? "good" : "fixed") : "badv" }, r.skipped ? "skipped" : pct(r.final)),
          h("td", null, r.tries),
          h("td", null, r.hint ? "yes" : ""),
          h("td", null, r.text))
      )
    );
    const firstBad = s.rows.findIndex((r) => r.first < 0.999);
    this.showDetail(firstBad >= 0 ? firstBad : 0);
    $("#rev-missed").disabled = !this.missedLines().length;
    $("#rev-again").disabled = false;
  },
  showDetail(k) {
    const r = this.lastSummary?.rows[k];
    for (const tr of $$("#rev-table tbody tr")) tr.classList.toggle("sel", Number(tr.dataset.k) === k);
    if (!r) return;
    const parts = [h("div", null, h("b", null, `Line ${r.n}: `), r.text)];
    if (r.en) parts.push(h("div", { class: "small" }, r.en));
    r.attempts.forEach((a, j) => {
      if (a.skipped) {
        parts.push(h("div", { class: "try" }, h("b", { class: "badv" }, `Try ${j + 1}: skipped`)));
        return;
      }
      parts.push(h("div", { class: "try" },
        h("b", { class: a.perfect ? "good" : "badv" }, `Try ${j + 1}: ${a.perfect ? "✓" : "✗"} ${pct(a.accuracy)}`),
        a.hint ? h("span", { class: "small" }, "  (hint)") : null,
        h("div", { class: "diff" }, this.diff(a.ops)),
        h("div", { class: "small" }, h("i", null, `heard: “${a.heard}”`))));
    });
    $("#rev-detail").replaceChildren(...parts);
  },

  // -------------------------------------------------------------- progress
  renderProgress() {
    if (!MANIFEST) return;
    const sc = scriptBySlug(S.script) || MANIFEST.scripts[0];
    $("#prog-title").textContent = `Progress: ${sc.title}, ${NAMES[S.role]} (${S.role})`;
    const fmtWhen = (t) => {
      if (!t) return "";
      const d = new Date(t);
      return d.toDateString() === new Date().toDateString()
        ? `today ${d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`
        : d.toLocaleDateString([], { month: "short", day: "numeric" });
    };
    const cls = (x) => (x >= 0.999 ? "good" : x >= 0.7 ? "fixed" : "badv");
    let practiced = 0;
    const trs = sc.turns
      .filter((t) => t.speaker === S.role)
      .map((t) => {
        const hist = Progress.get(sc.slug, t.n, t.text);
        if (!hist.length) {
          return h("tr", null, h("td", null, t.n), h("td", null, t.text), h("td", null, "0"),
            h("td", null, "—"), h("td", null, "—"), h("td", null, "—"), h("td", null, ""));
        }
        practiced++;
        const last = hist[hist.length - 1].a;
        const best = Math.max(...hist.map((x) => x.a));
        const avg = hist.reduce((a, x) => a + x.a, 0) / hist.length;
        return h("tr", null, h("td", null, t.n), h("td", null, t.text), h("td", null, hist.length),
          h("td", { class: cls(last) }, pct(last)), h("td", { class: cls(best) }, pct(best)),
          h("td", null, pct(avg)), h("td", null, fmtWhen(hist[hist.length - 1].t)));
      });
    $("#prog-table tbody").replaceChildren(...trs);
    $("#prog-sub").textContent =
      `${practiced} of your lines practiced so far. Saved in this browser only. ` +
      "Pick another script or role in the sidebar to see its lines.";
  },
};

// ------------------------------------------------------------------ microphones
async function refreshMics() {
  const sel = $("#mic");
  let devs = [];
  try {
    devs = (await navigator.mediaDevices.enumerateDevices()).filter((d) => d.kind === "audioinput");
  } catch { /* no media devices */ }
  const labelled = devs.filter((d) => d.label && d.deviceId !== "default" && d.deviceId !== "communications");
  if (!labelled.length) return;
  // a saved choice survives a new device id (same name)
  if (S.micId && !labelled.some((d) => d.deviceId === S.micId)) {
    const same = labelled.find((d) => d.label === S.micLabel);
    if (same) S.micId = same.deviceId;
  }
  sel.replaceChildren(new Option("Default microphone", ""), ...labelled.map((d) => new Option(d.label, d.deviceId)));
  sel.value = labelled.some((d) => d.deviceId === S.micId) ? S.micId : "";
  $("#mic-note").textContent = mic.label ? `In use: ${mic.label}` : "Pick the headset microphone if you have one.";
}

// ------------------------------------------------------------------ start a run
function readRange() {
  const f = $("#from").value.trim(), t = $("#to").value.trim();
  if ((f && !/^\d+$/.test(f)) || (t && !/^\d+$/.test(t))) return null;
  let from = f ? Number(f) : null, to = t ? Number(t) : null;
  if (from && to && from > to) [from, to] = [to, from];
  return { from, to };
}

function start(mode = "script", lines = null) {
  if (engine?.running || !MANIFEST || !asr.ready) return;
  const range = readRange();
  if (!range) {
    UI.note("Lines from/to must be numbers (or empty for the whole script).");
    return;
  }
  const cfg = { mode, slug: S.script, role: S.role, level: S.level, from: range.from, to: range.to, lines: lines || [] };
  UI.tab("conv");
  UI.note("");
  engine = new Engine(cfg);
  UI.running(true);
  engine.run();
}

// ------------------------------------------------------------------ keys
const KEYS = {
  ArrowLeft: "back", r: "retry", o: "otra_vez", s: "skip", Enter: "continue", ArrowRight: "continue",
  h: "hint", l: "hear", " ": "pause", Escape: "stop",
};
document.addEventListener("keydown", (e) => {
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  const t = e.target;
  const tag = (t && t.tagName) || "";
  if (/^(INPUT|SELECT|TEXTAREA)$/.test(tag) && t.type !== "radio" && t.type !== "checkbox") return;
  const cmd = KEYS[e.key.length === 1 ? e.key.toLowerCase() : e.key];
  if (!cmd || !(engine && engine.running)) return;
  e.preventDefault();
  engine.send(cmd);
});

// ------------------------------------------------------------------ wiring
function bindSettings() {
  const scriptSel = $("#script");
  scriptSel.replaceChildren(...MANIFEST.scripts.map((s) => new Option(s.title, s.slug)));
  if (!scriptBySlug(S.script)) S.script = MANIFEST.scripts[0].slug;
  scriptSel.value = S.script;
  scriptSel.onchange = () => {
    S.script = scriptSel.value;
    saveSettings();
    if (!$("#tab-progress").hidden) UI.renderProgress();
  };

  $("#role-a").textContent = `${NAMES.A} (A)`;
  $("#role-b").textContent = `${NAMES.B} (B)`;
  for (const r of $$('input[name="role"]')) {
    r.checked = r.value === S.role;
    r.onchange = () => {
      S.role = r.value;
      saveSettings();
      labels();
      if (!$("#tab-progress").hidden) UI.renderProgress();
    };
  }
  for (const r of $$('input[name="level"]')) {
    r.checked = r.value === S.level;
    r.onchange = () => {
      S.level = r.value;
      saveSettings();
    };
  }
  for (const r of $$('input[name="leniency"]')) {
    r.checked = r.value === S.leniency; // read for each line: works mid-run
    r.onchange = () => {
      S.leniency = r.value;
      saveSettings();
    };
  }
  $("#from").value = S.from || "";
  $("#to").value = S.to || "";
  for (const id of ["from", "to"]) {
    $(`#${id}`).oninput = () => {
      S[id] = $(`#${id}`).value.trim();
      saveSettings();
    };
  }
  $("#clear-range").onclick = () => {
    $("#from").value = $("#to").value = "";
    S.from = S.to = "";
    saveSettings();
  };
  const speed = $("#speed");
  speed.value = String(S.speed);
  speed.oninput = () => {
    S.speed = Math.round(Number(speed.value) * 20) / 20; // applies from his next line
    saveSettings();
    labels();
  };
  speed.onchange = () => speed.blur(); // so the arrow keys go back to the conversation
  $("#show-en").checked = !!S.showEn;
  $("#show-en").onchange = () => {
    S.showEn = $("#show-en").checked;
    saveSettings();
    UI.renderAll();
  };
  $("#mic").onchange = () => {
    const sel = $("#mic");
    S.micId = sel.value;
    S.micLabel = sel.value ? sel.options[sel.selectedIndex].textContent : "";
    saveSettings();
  };
  navigator.mediaDevices?.addEventListener?.("devicechange", refreshMics);
  labels();
}
function labels() {
  const sp = S.speed;
  $("#speed-label").textContent = `${sp.toFixed(2)}×${Math.abs(sp - 1) < 0.01 ? " (normal)" : sp < 1 ? " (slower)" : " (faster)"}`;
  $("#exam-info").textContent = `no hints, ${partnerName()} may reword`;
}

function bindButtons() {
  for (const b of $$("#controls button")) {
    b.addEventListener("click", () => {
      b.blur(); // keys keep working after a click
      engine?.send(b.dataset.cmd);
    });
  }
  $("#start-side").onclick = () => start("script");
  $("#start-main").onclick = () => start("script");
  for (const b of $$(".tabs button")) b.onclick = () => UI.tab(b.dataset.tab);
  $("#rev-table tbody").addEventListener("click", (e) => {
    const tr = e.target.closest("tr[data-k]");
    if (tr) UI.showDetail(Number(tr.dataset.k));
  });
  $("#rev-missed").onclick = () => {
    const lines = UI.missedLines();
    if (lines.length) start("lines", lines);
  };
  $("#rev-again").onclick = () => {
    const c = UI.lastSummary?.cfg;
    if (c && c.mode === "lines") start("lines", c.lines);
    else start("script");
  };
}

// ------------------------------------------------------------------ the speech model
const fmtMB = (bytes) => `${Math.round(bytes / 1e6)} MB`;
async function loadModel() {
  const card = $("#model-card");
  const chip = $("#model-chip");
  let cached = false;
  $("#model-title").textContent = "Getting the speech model ready…";
  chip.textContent = "Speech model: starting…";
  asr.onPlan = async (p) => {
    cached = await modelCached(p.repo, p.device);
    if (asr.ready) return;
    $("#model-title").textContent = cached
      ? "Loading the speech model from this browser…"
      : `Downloading the speech model (one time only, about ${p.mb} MB)`;
    $("#model-text").textContent = cached
      ? "It was saved on your first visit."
      : "It is saved in this browser, so next time it loads in seconds. Keep this tab open.";
  };
  let lastStatus = "";
  asr.onStatus = (t) => {
    lastStatus = t;
    if (!asr.ready) chip.textContent = `Speech model: ${t.replace(/…$/, "").toLowerCase()}…`;
  };
  asr.onProgress = (p) => {
    const frac = p.total ? Math.min(1, p.loaded / p.total) : 0;
    $("#model-bar").style.width = `${Math.round(frac * 100)}%`;
    $("#model-text").textContent = `${fmtMB(p.loaded)} of ${fmtMB(p.total)}${cached ? "" : " · saved in this browser for next time"}`;
    chip.textContent = `Speech model: ${Math.round(frac * 100)}%`;
  };
  try {
    const t0 = performance.now();
    const r = await asr.load(ASR_MODEL, ASR_DEVICE);
    const where = r.device === "webgpu" ? "graphics card" : "processor";
    card.classList.add("ready");
    $("#model-title").textContent = "Speech model ready";
    $("#model-text").textContent = `Whisper ${r.model}, running on this computer's ${where}. Nothing you say is uploaded.`;
    chip.textContent = `Speech model ready (${where})`;
    chip.classList.add("ready");
    console.info(`[asr] ${r.repo} on ${r.device}: ready in ${Math.round(performance.now() - t0)} ms, warm-up ${r.warmMs} ms`);
    if (r.device !== "webgpu") {
      const s = $("#slow-note");
      s.hidden = false;
      s.textContent = "This browser cannot use the graphics card for speech, so each line may take a few seconds to check.";
    }
    try {
      await navigator.storage?.persist?.(); // ask the browser to keep the model
    } catch { /* fine */ }
  } catch (e) {
    console.error(e);
    card.classList.add("error");
    $("#model-title").textContent = "The speech model could not load";
    $("#model-text").textContent =
      `${e.message || e}. ${lastStatus ? `(while: ${lastStatus}) ` : ""}Check the internet connection and reload the page. Use Chrome or Edge.`;
    chip.textContent = "Speech model: failed";
    chip.classList.add("error");
  }
  UI.updateStart();
}

// ------------------------------------------------------------------ test hook: fake microphone
// ?fakemic=1 replaces the microphone with an audio graph that "says" the
// current line (its second-voice clip), so a run can be tested end to end
// without a person. window.__fakeMic.plan = ["right", "wrong", "silent", ...]
// sets what each turn says (default "right"); .heard = ["otra vez"] replaces
// the next transcript(s).
function installFakeMic() {
  const fake = { ctx: null, dest: null, plan: [], mode: "right", delay: 700, plays: [], heard: [] };
  window.__fakeMic = fake;
  const ensure = async () => {
    if (!fake.ctx) {
      fake.ctx = new AudioContext();
      fake.dest = fake.ctx.createMediaStreamDestination();
    }
    await fake.ctx.resume();
  };
  navigator.mediaDevices.getUserMedia = async () => {
    await ensure();
    return fake.dest.stream;
  };
  navigator.mediaDevices.enumerateDevices = async () => [
    { deviceId: "fake-mic", kind: "audioinput", label: "Fake microphone (test)", groupId: "" },
  ];
  document.addEventListener("sp:listening", async (e) => {
    const { i, item } = e.detail;
    const mode = fake.plan.length ? fake.plan.shift() : fake.mode;
    fake.plays.push({ i, n: item.turn.n, mode });
    if (mode === "silent") return;
    let url = item.turn.me;
    if (mode === "wrong") {
      const sc = scriptBySlug(item.slug);
      const others = sc.turns.filter((t) => t.n !== item.turn.n);
      url = others[(item.turn.n * 7) % others.length].me;
    }
    await ensure();
    const buf = await fetch(dataURL(url)).then((r) => r.arrayBuffer()).then((b) => fake.ctx.decodeAudioData(b));
    await sleep(fake.delay);
    const src = fake.ctx.createBufferSource();
    src.buffer = buf;
    src.connect(fake.dest);
    src.start();
  });
}

// ------------------------------------------------------------------ init
async function init() {
  if (FAKE_MIC) installFakeMic();
  bindButtons();
  window.addEventListener("error", (e) => UI.note(`Error: ${e.message}`));
  window.addEventListener("unhandledrejection", (e) => console.error(e.reason));
  const modelP = loadModel();
  try {
    const r = await fetch("data/manifest.json", { cache: "no-cache" });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    MANIFEST = await r.json();
    Object.assign(NAMES, MANIFEST.names || {});
    bindSettings();
  } catch (e) {
    UI.note(`Could not load the scripts (data/manifest.json): ${e.message}. Reload the page.`);
    return;
  }
  UI.updateStart();
  try {
    const perm = await navigator.permissions?.query({ name: "microphone" });
    if (perm?.state === "granted") refreshMics();
  } catch { /* Firefox: no microphone permission query */ }
  await modelP;
}

// for testing from the console: SP.transcribeClip("audio/<hash>.mp3") -> {text, ms}
async function transcribeClip(path) {
  const bytes = await fetch(dataURL(path)).then((r) => r.arrayBuffer());
  const buf = await new OfflineAudioContext(1, 1, 16000).decodeAudioData(bytes);
  const audio = await to16k(buf.getChannelData(0), buf.sampleRate);
  const t0 = performance.now();
  const r = await asr.transcribe(audio);
  return { text: r.text, ms: Math.round(performance.now() - t0), workerMs: r.ms };
}
window.SP = { UI, get engine() { return engine; }, asr, mic, S, Progress, start, transcribeClip, get manifest() { return MANIFEST; } };

init();
