// public 化の確認が3段あるとき、最初の段（I want to make this repository public）でカードが出て、
// 「続ける」を選んだら、最後の段（Make this repository public）と送信ではもうカードが出ないこと。「やめる」なら先へ進まないこと
"use strict";
const http = require("node:http");
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert");
const { launch, sleep } = require("./cdp");

async function serve() {
  const posts = [];
  const srv = http.createServer((req, res) => {
    const u = new URL(req.url, "http://x");
    if (req.method === "POST") { posts.push(u.pathname); res.writeHead(200).end("ok"); return; }
    if (u.pathname.startsWith("/ext/")) {
      const p = path.join(__dirname, "..", u.pathname.slice(5));
      res.writeHead(200, { "Content-Type": "text/javascript; charset=utf-8" });
      fs.createReadStream(p).pipe(res);
      return;
    }
    res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
    fs.createReadStream(path.join(__dirname, "visibility.html")).pipe(res);
  }).listen(0, "127.0.0.1");
  await new Promise((r) => srv.once("listening", r));
  return { srv, posts, base: `http://127.0.0.1:${srv.address().port}/me/sandbox/settings` };
}

async function flow(choice) {
  const { srv, posts, base } = await serve();
  const b = await launch(base);
  if (!b) { srv.close(); return "skip"; }
  try {
    for (let i = 0; i < 100 && !(await b.evaluate("!!document.getElementById('b1') && !!window.Status2026Detect").catch(() => false)); i++) await sleep(100);
    await b.clickSelector("#b1");
    await sleep(300);
    assert.strictEqual(await b.evaluate("window.__audits"), 1, "最初の段でカードが出ていません");
    assert.strictEqual(await b.evaluate("document.getElementById('s2').hidden"), true, "判定の前に次の段へ進んでいます");
    if (choice === "go") {
      await b.key("Tab", "Tab", 9); // 「やめる」→「続ける」へ
      await b.key("Enter", "Enter", 13);
    } else {
      await b.key("Enter", "Enter", 13); // フォーカスは「やめる」
    }
    await sleep(500);
    const answers = JSON.parse(await b.evaluate("JSON.stringify(window.__answers)"));
    assert.deepStrictEqual(answers.map((a) => a.proceed), [choice === "go"]);
    if (choice === "stop") {
      assert.strictEqual(await b.evaluate("document.getElementById('s2').hidden"), true, "「やめる」なのに先へ進みました");
      assert.strictEqual(await b.evaluate("!!document.querySelector('[data-status2026=notice]')"), true, "「やめる」のあとのお知らせが出ていません");
      assert.deepStrictEqual(posts, []);
      return "ok";
    }
    assert.strictEqual(await b.evaluate("document.getElementById('s2').hidden"), false, "「続ける」のあと次の段へ進みません");
    assert.strictEqual(await b.evaluate("document.querySelectorAll('[data-status2026]').length"), 0, "「続ける」のあともカードが残り、次の段に重なっています");
    await b.clickSelector("#b2");
    await sleep(200);
    await b.clickSelector("#b3");
    for (let i = 0; i < 30 && (await b.evaluate("window.__posted.length")) === 0; i++) await sleep(100);
    assert.strictEqual(await b.evaluate("window.__audits"), 1, "最後の段でもう一度カードが出ました");
    assert.deepStrictEqual(JSON.parse(await b.evaluate("JSON.stringify(window.__posted)")), ["sent"]);
    assert.deepStrictEqual(posts, ["/me/sandbox/settings/set_visibility"]);
    return "ok";
  } finally {
    await b.close();
    srv.close();
  }
}

(async () => {
  const go = await flow("go");
  if (go === "skip") { console.log("Chrome がないので飛ばします"); return; }
  await flow("stop");
  console.log("ok: public 化の3段の確認で、カードは最初の段だけ。「続ける」で最後まで進み送信、「やめる」で先へ進まずお知らせが出る");
})().catch((e) => { console.error(e); process.exit(1); });
