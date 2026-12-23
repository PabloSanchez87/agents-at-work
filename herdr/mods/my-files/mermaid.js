// Mermaid fences rendered to PNG with mermaid-cli, always on this machine.
// One render at a time (each starts a Chromium); results live in the hidden .cache/ folder,
// which doesn't trigger a mod reload.
import { exec, appHome, readTextFile, writeTextFile } from "herdr";
import { execPath, isWinPath } from "./wsl.js";
import * as fs from "fs/promises";

// Set to an absolute mmdc path to skip the lookup (node beside it is used when present).
const MMDC = "";
// Dev: skip the fnm / PATH / login-shell lookup, so a bogus MMDC exercises the fallback.
const NO_LOOKUP = false;

const REL = "mods/my-files/.cache/";      // image() paths are relative to ~/.config/herdr-app
// Windows app (appHome() is C:\…, WSL mode): fs/promises grants nothing there ("outside every granted
// read root", even inside appHome; checked on 0.1.19), so text goes through
// readTextFile/writeTextFile and the PNG header through exec in the distro.
const WIN = isWinPath(appHome());
const readText = (p) => (WIN ? readTextFile(p) : fs.readFile(p, "utf8"));
async function writeText(p, text) {
  if (!WIN) return fs.writeFile(p, text);
  await mkdirCache();
  await writeTextFile(p, text, await readTextFile(p));   // the current text, or null: a new file
}
const mkdirCache = async () => (WIN ? exec("mkdir", ["-p", "--", await xdir()]) : fs.mkdir(dir(), { recursive: true }));
/** First 24 bytes of the key's PNG (for IHDR), or null when it isn't there. */
async function pngHead(key) {
  if (!WIN) {
    const abs = dir() + key + ".png";
    return (await fs.exists(abs).catch(() => false)) ? fs.readFile(abs) : null;
  }
  const r = await exec("sh", ["-c", '[ -f "$1" ] && od -An -tu1 -N24 -- "$1"', "fp", (await xdir()) + key + ".png"]).catch(() => null);
  if (!r || r.code !== 0) return null;
  return Uint8Array.from(r.stdout.trim().split(/\s+/).map(Number));
}
const TIMEOUT = 20000, KEEP = 200;
const SIZES = "sizes.json", MAX_SIZES = 2 * KEEP;   // PNG sizes, so a re-render's placeholder has the final height

export const MISSING = "Install @mermaid-js/mermaid-cli to render diagrams";
export const NO_BROWSER = "Mermaid needs Google Chrome or Chromium";

const BROWSERS = [
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/Applications/Chromium.app/Contents/MacOS/Chromium",
  "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
  "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
];
// $PUPPETEER_EXECUTABLE_PATH, then the given paths (also under ~/Applications), then Linux names.
const FIND_BROWSER = 'for p in "$PUPPETEER_EXECUTABLE_PATH" "$@"; do [ -n "$p" ] && [ -x "$p" ] && { printf %s "$p"; exit 0; }; ' +
  'case "$p" in /Applications/*) q="$HOME$p"; [ -x "$q" ] && { printf %s "$q"; exit 0; };; esac; done; ' +
  'for n in google-chrome google-chrome-stable chromium chromium-browser; do command -v "$n" && exit 0; done; exit 1';
// Prints "<mmdc>\n<node or empty>" for a path or a bare name; exit 3 when it isn't there.
// A leading ~/ is the shell's $HOME (in WSL mode home() is the Windows one).
const LOCATE = 'case "$1" in "~/"*) set -- "$HOME/${1#"~/"}";; esac; m=$(command -v "$1") || exit 3; [ -x "$m" ] || exit 3; d=$(dirname "$m"); printf "%s\\n" "$m"; [ -x "$d/node" ] && printf %s "$d/node"; exit 0';
// Keeps the KEEP newest PNGs (and their .mmd), plus the KEEP newest stray .mmd files.
const PRUNE = 'cd "$1" 2>/dev/null || exit 0; ls -t -- *.png 2>/dev/null | tail -n +$(($2 + 1)) | while IFS= read -r f; do rm -f -- "$f" "${f%.png}.mmd"; done; ' +
  'ls -t -- *.mmd 2>/dev/null | tail -n +$(($2 + 1)) | while IFS= read -r f; do [ -e "${f%.mmd}.png" ] || rm -f -- "$f"; done';

const dir = () => appHome() + "/" + REL;
// dir() as exec() sees it: the same in Linux and macOS; in the Windows app's WSL mode, the distro's path.
const xdir = () => execPath(dir());

/** 32-bit FNV-1a as 8 hex digits. */
export function fnv1a(s) {
  let h = 0x811c9dc5;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 0x01000193) >>> 0; }
  return h.toString(16).padStart(8, "0");
}

export const themeOf = (dark) => (dark ? "dark" : "default");
export const cacheKey = (source, theme) => fnv1a(source + "|" + theme);
export const imagePath = (key) => REL + key + ".png";
/** Key of a render at another -s scale; scale 2 keeps the plain key. */
export const scaledKey = (key, scale) => (scale === 2 ? key : `${key}-s${scale}`);

function pngSize(u8) {
  const be = (o) => ((u8[o] << 24) >>> 0) + (u8[o + 1] << 16) + (u8[o + 2] << 8) + u8[o + 3];
  return u8.length > 24 && u8[1] === 80 && u8[2] === 78 && u8[3] === 71 ? { w: be(16), h: be(20) } : null;
}

/** mmdc's stderr without the stack: the message and the parser's pointer lines. */
function trimError(text) {
  const out = [];
  for (const line of String(text ?? "").split("\n")) {
    if (/^\s+at /.test(line) || /\((https?|file):\/\//.test(line)) break;
    if (line.trim() || out.length) out.push(line.replace(/\s+$/, ""));
  }
  while (out.length && !out[out.length - 1]) out.pop();
  const msg = out.slice(0, 8).join("\n").trim();
  return (msg.length > 600 ? msg.slice(0, 600) + "…" : msg) || "Mermaid could not render this diagram";
}

/**
 * One per mod copy. request() answers through each waiter's done(result, cx), where result is
 * { ok: true, path, w, h } | { error, setup?: true }. Waiters whose alive() turns false are skipped.
 */
export class Mermaid {
  constructor() {
    this.tool = null;          // Promise<{ cmd, pre, pp } | { error }>, resolved once
    this.known = new Map();    // key -> result (renders and real errors; never timeouts)
    this.jobs = new Map();     // key -> { key, source, waiters } queued or running
    this.queue = [];
    this.busy = false;
    this.closed = false;
    this.sizes = new Map();    // key -> { w, h } of every PNG seen, persisted in .cache/sizes.json
    this.ready = Promise.resolve().then(() => readText(dir() + SIZES)).then((t) => {
      for (const [k, v] of Object.entries(JSON.parse(t))) if (v?.w > 0 && v?.h > 0) this.sizes.set(k, { w: v.w, h: v.h });
    }).catch(() => {});
    this.saving = Promise.resolve();
  }

  close() { this.closed = true; this.queue = []; this.jobs.clear(); }

  /** Called once at copy start: LRU-ish by mtime (cache hits are touched). */
  prune() {
    return xdir().then((d) => exec("sh", ["-c", PRUNE, "fp", d, String(KEEP)])).catch(() => {});
  }

  /** A result already known this session, or null. */
  cached(key) { return this.known.get(key) ?? null; }

  pending() { return this.jobs.size; }

  /** Pixel size of the key's PNG, from this or an earlier session; null when never seen. */
  size(key) { return this.sizes.get(key) ?? null; }

  /** Before first paint: PNGs already on disk become known, so they show without a placeholder. */
  async prepare(keys) {
    await this.ready;
    for (const key of keys) {
      if (this.closed) return;
      if (this.known.has(key) || this.jobs.has(key)) continue;
      const hit = await this.load(key).catch(() => null);
      if (hit) this.known.set(key, hit);
    }
  }

  /** Retry of a setup notice: forget the mmdc / browser lookup and every setup error. */
  retrySetup() {
    this.tool = null;
    for (const [k, v] of this.known) if (v.setup) this.known.delete(k);
  }

  /** Retry of a render error: forget it, so the next request renders again. */
  forget(key) { if (this.known.get(key)?.error) this.known.delete(key); }

  /** d = { key, source, theme: "dark" | "default", scale? } (scale defaults to 2) */
  request(d, waiter, cx) {
    if (this.closed) return;
    const key = d.key;
    const hit = this.known.get(key);
    if (hit) return waiter.done(hit, cx);
    const job = this.jobs.get(key);
    if (job) { job.waiters.push(waiter); return; }
    const j = { ...d, waiters: [waiter] };
    this.jobs.set(key, j);
    this.queue.push(j);
    this.pump(cx);
  }

  pump(cx) {
    if (this.busy || this.closed) return;
    let job;
    while ((job = this.queue.shift()) && !job.waiters.some((w) => w.alive())) this.jobs.delete(job.key);
    if (!job) return;
    this.busy = true;
    cx.spawn(async (cx) => {
      let finish = null;
      const answer = (res) => {
        if (!this.jobs.has(job.key)) return;
        this.jobs.delete(job.key);
        if (!res.timeout) this.known.set(job.key, res);
        for (const w of job.waiters) if (w.alive()) w.done(res, cx);
      };
      try { finish = await this.run(job, cx, answer); }
      catch (e) { answer({ error: String(e?.message ?? e) }); }
      // A timed-out mmdc keeps running until exec's own limit: wait, so only one Chromium runs.
      if (finish) await finish.proc;   // never rejects
      this.busy = false;
      this.pump(cx);
    });
  }

  /** Renders one job, answering as soon as it is known. Returns { proc }, the still-running exec, on a timeout
   *  (wrapped: an async function returning a promise would wait for it). */
  async run(job, cx, answer) {
    // Already on disk (an earlier session, another copy): no mmdc or browser needed.
    const done = await this.load(job.key);
    if (done) { answer(done); return null; }
    const tool = await (this.tool ??= this.resolve());
    if (tool.error) { answer({ error: tool.error, setup: true }); return null; }
    await writeText(dir() + job.key + ".mmd", job.source);
    const base = (await xdir()) + job.key;
    const args = [...tool.pre, "-i", base + ".mmd", "-o", base + ".png", "-t", job.theme, "-b", "transparent", "-s", String(job.scale ?? 2), "-q", "-p", tool.pp];
    const proc = exec(tool.cmd, args).then((r) => ({ r }), (e) => ({ e }));
    /** @type {any} */ let timer;   // set synchronously by the Promise executor
    const late = new Promise((ok) => { timer = cx.timer.after(TIMEOUT, () => ok({ timeout: true })); });
    const first = await Promise.race([proc, late]);
    timer.cancel();
    if (first.timeout) { answer({ error: `Rendering took longer than ${TIMEOUT / 1000} s`, timeout: true }); return { proc }; }
    if (first.e) { answer({ error: `Cannot run mmdc: ${String(first.e.message ?? first.e)}` }); return null; }
    if (first.r.code !== 0) { answer({ error: trimError(first.r.stderr || first.r.stdout) }); return null; }
    answer((await this.load(job.key)) ?? { error: "mmdc finished without writing a PNG" });
    return null;
  }

  /** A PNG already in .cache/, with its size from IHDR; null when absent. */
  async load(key) {
    const head = await pngHead(key).catch(() => null);
    if (!head) return null;
    const size = pngSize(head);
    if (!size) return null;
    xdir().then((d) => exec("touch", [d + key + ".png"])).catch(() => {});   // keeps it among the newest for prune()
    this.remember(key, size);
    return { ok: true, path: imagePath(key), w: size.w, h: size.h };
  }

  /** Records a PNG size; sizes.json keeps the MAX_SIZES most recent. */
  remember(key, size) {
    const old = this.sizes.get(key);
    if (old && old.w === size.w && old.h === size.h) return;
    this.sizes.delete(key);
    this.sizes.set(key, { w: size.w, h: size.h });
    while (this.sizes.size > MAX_SIZES) this.sizes.delete(this.sizes.keys().next().value);
    this.saving = this.saving.then(async () => {
      if (!WIN) await mkdirCache();
      await writeText(dir() + SIZES, JSON.stringify(Object.fromEntries(this.sizes)));
    }).catch(() => {});
  }

  /** node + mmdc, then a browser for puppeteer. */
  async resolve() {
    let tool = MMDC ? await locate(MMDC) : null;
    if (!tool && !NO_LOOKUP) tool = (await locate("~/.local/share/fnm/aliases/default/bin/mmdc")) ?? (await locate("mmdc")) ?? (await viaShell());
    if (!tool) return { error: MISSING };
    const b = await exec("sh", ["-c", FIND_BROWSER, "fp", ...BROWSERS]).catch(() => null);
    const browser = b?.code === 0 ? b.stdout.trim().split("\n")[0] : "";
    if (!browser) return { error: NO_BROWSER };
    await mkdirCache();
    await writeText(dir() + "puppeteer.json", JSON.stringify({ executablePath: browser, headless: "shell" }));
    return { ...tool, pp: (await xdir()) + "puppeteer.json", browser };
  }
}

/** { cmd, pre } that runs mmdc, verified with --version; null when it doesn't run. */
async function locate(path) {
  const r = await exec("sh", ["-c", LOCATE, "fp", path]).catch(() => null);
  if (!r || r.code !== 0) return null;
  const [mmdc, node] = r.stdout.split("\n");
  // node beside mmdc: no reliance on the shebang finding node on exec's minimal PATH.
  const tool = node ? { cmd: node, pre: [mmdc] } : { cmd: mmdc, pre: [] };
  const v = await exec(tool.cmd, [...tool.pre, "--version"]).catch(() => null);
  return v?.code === 0 ? { ...tool, version: v.stdout.trim() } : null;
}

/** Last resort: a login shell's PATH (fnm in fish gives a per-session path, valid while it lives). */
async function viaShell() {
  const s = await exec("sh", ["-c", 'printf %s "$SHELL"']).catch(() => null);
  const shells = ["fish", "/opt/homebrew/bin/fish", "/usr/local/bin/fish"];
  if (s?.stdout && !shells.includes(s.stdout)) shells.push(s.stdout);
  for (const sh of shells) {
    const r = await exec(sh, ["-lic", "command -v mmdc"]).catch(() => null);
    const path = r?.stdout.split("\n").map((l) => l.trim()).find((l) => l.startsWith("/"));
    if (path) { const tool = await locate(path); if (tool) return tool; }
  }
  return null;
}
