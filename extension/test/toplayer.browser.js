// 本物の Chrome（headless）で、GitHub の modal dialog が開いていてもカードがいちばん上に出ることを確かめる
//   node extension/test/toplayer.browser.js   （Chrome がなければ飛ばす）
"use strict";
const http = require("node:http");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { spawn } = require("node:child_process");
const assert = require("node:assert");

const CHROME = process.env.CHROME || "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const ROOT = path.join(__dirname, "..");
const SHOT = process.env.TOPLAYER_SCREENSHOT || "";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function main() {
  if (!fs.existsSync(CHROME)) {
    console.log("Chrome がないので飛ばします");
    return;
  }
  const srv = http.createServer((req, res) => {
    const p = path.join(ROOT, decodeURIComponent(new URL(req.url, "http://x").pathname));
    if (!p.startsWith(ROOT) || !fs.existsSync(p)) { res.writeHead(404).end(); return; }
    res.writeHead(200, { "Content-Type": p.endsWith(".html") ? "text/html; charset=utf-8" : "text/javascript; charset=utf-8" });
    fs.createReadStream(p).pipe(res);
  }).listen(0, "127.0.0.1");
  await new Promise((r) => srv.once("listening", r));
  const url = `http://127.0.0.1:${srv.address().port}/test/toplayer.html`;
  const prof = fs.mkdtempSync(path.join(os.tmpdir(), "s2026-chrome-"));
  const chrome = spawn(CHROME, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${prof}`, "--no-first-run",
    "--window-size=1280,900", "about:blank"], { stdio: "ignore" });
  try {
    let port;
    for (let i = 0; i < 100 && !port; i++) {
      await sleep(100);
      try { port = fs.readFileSync(path.join(prof, "DevToolsActivePort"), "utf8").split("\n")[0]; } catch (e) { /* まだ */ }
    }
    const target = await (await fetch(`http://127.0.0.1:${port}/json/new?${encodeURIComponent(url)}`, { method: "PUT" })).json();
    const ws = new WebSocket(target.webSocketDebuggerUrl);
    await new Promise((r) => ws.addEventListener("open", r, { once: true }));
    let id = 0;
    const pending = new Map();
    ws.addEventListener("message", (m) => {
      const d = JSON.parse(m.data);
      if (d.id && pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); }
    });
    const send = (method, params = {}) => new Promise((r) => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
    const evaluate = async (expr) => {
      const r = (await send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true })).result;
      if (r.exceptionDetails) throw new Error(`${expr.slice(0, 60)}: ${r.exceptionDetails.exception && r.exceptionDetails.exception.description}`);
      return r.result.value;
    };

    for (let i = 0; i < 100 && !(await evaluate(`!!document.getElementById("gh") && document.readyState === "complete"`)); i++) await sleep(100);
    // GitHub の確認ダイアログを開く（top layer）→ そのあとでカードを出す
    await evaluate(`document.getElementById("gh").showModal(); true`);
    await sleep(200);
    const before = await evaluate(`(() => { const e = document.elementFromPoint(innerWidth/2, innerHeight/2); return e && (e.closest("#gh") ? "github" : e.tagName); })()`);
    assert.strictEqual(before, "github", await evaluate(`JSON.stringify({ open: document.getElementById("gh").open, rect: document.getElementById("gh").getBoundingClientRect(), w: innerWidth, h: innerHeight })`));
    await evaluate(`window.postMessage({ __status2026: "ask", id: "t1", op: { action: "repo_visibility", repo: "me/sandbox", to: "public", key: "visibility:me/sandbox" } }, location.origin); true`);
    await sleep(400);
    const top = await evaluate(`(() => { const e = document.elementFromPoint(innerWidth/2, innerHeight/2); return e ? (e.closest("[data-status2026]") ? "status2026" : e.closest("#gh") ? "github" : e.tagName) : null; })()`);
    if (SHOT) {
      const shot = await send("Page.captureScreenshot", { format: "png" });
      fs.writeFileSync(SHOT, Buffer.from(shot.result.data, "base64"));
    }
    assert.strictEqual(top, "status2026", "カードが GitHub のダイアログより上に見えていません");
    // GitHub のダイアログの上でも、カードのボタンが押せる（Esc ＝ やめる）
    await send("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
    await send("Input.dispatchKeyEvent", { type: "keyUp", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27 });
    await sleep(300);
    const answers = await evaluate(`JSON.stringify(window.__answers)`);
    assert.deepStrictEqual(JSON.parse(answers).map((a) => a.proceed), [false]);
    const after = await evaluate(`(() => ({ card: !!document.querySelector("[data-status2026=card]"), notice: !!document.querySelector("[data-status2026=notice]"), gh: document.getElementById("gh").open }))()`);
    assert.deepStrictEqual(after, { card: false, notice: true, gh: true }); // カードだけ閉じてお知らせが出る。GitHub のダイアログはそのまま
    console.log("ok: GitHub の modal dialog の上にカードが出て、Esc（やめる）で閉じる");
    ws.close();
  } finally {
    const exited = new Promise((r) => chrome.once("exit", r));
    chrome.kill();
    await Promise.race([exited, sleep(3000)]);
    srv.close();
    try { fs.rmSync(prof, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); } catch (e) { /* 一時フォルダは OS が片付ける */ }
  }
}

main().catch((e) => { console.error(e); process.exit(1); });
