// 拡張を読み込んだ Chromium から、本物のローカルAPI（status2026.local_api）に「接続テスト」が通ることを確かめる
//   node extension/test/origin.browser.js   （Playwright の Chromium がなければ飛ばす。Google Chrome は --load-extension を受け付けないため）
// Chrome は拡張からの GET に Origin を付けない。ローカルAPIは Origin で拡張を見分けるので、POST で呼ぶ必要がある（その確認）
"use strict";
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawn, execFileSync } = require("node:child_process");
const assert = require("node:assert");

const ROOT = path.join(__dirname, "..", "..");
const EXT = path.join(ROOT, "extension");
const ID = "lnfdldcbijgdabagigeioncdddcnpaoa";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function findChromium() {
  if (process.env.CHROMIUM) return process.env.CHROMIUM;
  const base = path.join(os.homedir(), "Library", "Caches", "ms-playwright");
  if (!fs.existsSync(base)) return null;
  for (const d of fs.readdirSync(base).filter((x) => x.startsWith("chromium-")).sort().reverse()) {
    const p = path.join(base, d, "chrome-mac-arm64", "Google Chrome for Testing.app", "Contents", "MacOS", "Google Chrome for Testing");
    if (fs.existsSync(p)) return p;
  }
  return null;
}

async function main() {
  const chromium = findChromium();
  if (!chromium) {
    console.log("Playwright の Chromium がないので飛ばします");
    return;
  }
  const state = fs.mkdtempSync(path.join(os.tmpdir(), "s2026-state-"));
  const env = { ...process.env, STATUS2026_STATE_DIR: state, STATUS2026_MODEL_DISABLED: "1" };
  const port = 18790 + Math.floor(Math.random() * 1000);
  const api = spawn("uv", ["run", "python", "-m", "status2026.local_api", "--port", String(port)], { cwd: ROOT, env, stdio: "ignore" });
  const prof = fs.mkdtempSync(path.join(os.tmpdir(), "s2026-chromium-"));
  let ch;
  try {
    for (let i = 0; i < 100 && !fs.existsSync(path.join(state, "extension_token")); i++) await sleep(100);
    await sleep(500);
    const token = fs.readFileSync(path.join(state, "extension_token"), "utf8").trim();
    ch = spawn(chromium, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${prof}`, `--disable-extensions-except=${EXT}`,
      `--load-extension=${EXT}`, "--no-first-run", "about:blank"], { stdio: "ignore" });
    let dport;
    for (let i = 0; i < 100 && !dport; i++) {
      await sleep(100);
      try { dport = fs.readFileSync(path.join(prof, "DevToolsActivePort"), "utf8").split("\n")[0]; } catch (e) { /* まだ */ }
    }
    let loaded = false;
    for (let i = 0; i < 50 && !loaded; i++) {
      const list = await (await fetch(`http://127.0.0.1:${dport}/json/list`)).json();
      loaded = list.some((t) => t.url.includes(ID));
      if (!loaded) await sleep(200);
    }
    assert.ok(loaded, `拡張（ID ${ID}）が読み込まれていません（manifest.json の key を確かめる）`);
    const t = await (await fetch(`http://127.0.0.1:${dport}/json/new?${encodeURIComponent(`chrome-extension://${ID}/options.html`)}`, { method: "PUT" })).json();
    const ws = new WebSocket(t.webSocketDebuggerUrl);
    await new Promise((r) => ws.addEventListener("open", r, { once: true }));
    let n = 0;
    const pend = new Map();
    ws.addEventListener("message", (m) => { const d = JSON.parse(m.data); if (pend.has(d.id)) { pend.get(d.id)(d); pend.delete(d.id); } });
    const evaluate = (expression) => new Promise((r) => {
      const i = ++n;
      pend.set(i, (d) => r(d.result && d.result.result && d.result.result.value));
      ws.send(JSON.stringify({ id: i, method: "Runtime.evaluate", params: { expression, awaitPromise: true, returnByValue: true } }));
    });
    for (let i = 0; i < 50 && (await evaluate("typeof chrome !== 'undefined' && !!chrome.storage && document.readyState")) !== "complete"; i++) await sleep(100);
    const health = (tok) => evaluate(`new Promise((res) => chrome.storage.local.set({ port: ${port}, token: ${JSON.stringify(tok)} },
      () => chrome.runtime.sendMessage({ type: "health" }, (x) => res(JSON.stringify(x)))))`);
    const ok = JSON.parse(await health(token));
    assert.strictEqual(ok.ok, true, `接続テストが通りません：${ok.error}`);
    assert.strictEqual(ok.model_disabled, true);
    const bad = JSON.parse(await health("wrong-token"));
    assert.strictEqual(bad.ok, false);
    assert.match(bad.error, /401/);
    console.log("ok: 拡張（service worker）から、ローカルAPIの接続テストが通る（Origin・トークンの確認を通過）");
    const ic = JSON.parse(await evaluate(`new Promise((res) => chrome.runtime.sendMessage({ type: "sageIcons" }, (x) => res(JSON.stringify(x))))`));
    assert.strictEqual(ic.ok, true, `賢人のアイコンが読めません：${ic.error}`);
    assert.deepStrictEqual(Object.keys(ic.icons).sort(), ["michinaga", "murasaki", "pending", "seimei", "sweyn"]);
    for (const u of Object.values(ic.icons)) assert.match(u, /^data:image\/svg\+xml;charset=utf-8,%3Csvg/);
    console.log("ok: 拡張に同梱した賢人のアイコン（SVG）を、外部に取りに行かずに data: URL で渡せる");
    ws.close();
  } finally {
    if (ch) { const e = new Promise((r) => ch.once("exit", r)); ch.kill(); await Promise.race([e, sleep(3000)]); }
    api.kill();
    for (const d of [prof, state]) { try { fs.rmSync(d, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); } catch (e) { /* noop */ } }
  }
}

main().catch((e) => { console.error(e); process.exit(1); });
