// main.js を、ブラウザに似せた最小の環境で動かす（fetch の保留・続ける・やめる）
"use strict";
const test = require("node:test");
const assert = require("node:assert");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function env(answer) {
  const listeners = {};
  const sent = [];
  const win = {
    location: { href: "https://github.com/me/sandbox/settings", origin: "https://github.com" },
    addEventListener(t, fn) { (listeners[t] = listeners[t] || []).push(fn); },
    postMessage(data) {
      if (data.__status2026 === "ask") {
        sent.push(data.op);
        setTimeout(() => (listeners.message || []).forEach((fn) => fn({ source: win, data: { __status2026: "answer", id: data.id, proceed: answer(data.op) } })), 5);
      }
    },
    fetch: async (input, init) => { sent.push({ realFetch: String(input) }); return { ok: true }; },
  };
  class XMLHttpRequest {}
  XMLHttpRequest.prototype.open = function () {};
  XMLHttpRequest.prototype.send = function () {};
  class HTMLFormElement {}
  HTMLFormElement.prototype.submit = function () {};
  const ctx = { window: win, location: win.location, console, setTimeout, Promise, URL, URLSearchParams, FormData, Blob, Request,
                DOMException, XMLHttpRequest, HTMLFormElement, Element: class {}, HTMLInputElement: class {}, Date, JSON, Map, WeakSet };
  ctx.globalThis = ctx;
  vm.createContext(ctx);
  for (const f of ["detect.js", "main.js"]) vm.runInContext(fs.readFileSync(path.join(__dirname, "..", f), "utf8"), ctx);
  return { win, sent };
}

const publicBody = { method: "POST", body: new URLSearchParams("visibility=public") };

test("やめる：fetch は送られず AbortError", async () => {
  const { win, sent } = env(() => false);
  await assert.rejects(win.fetch("/me/sandbox/settings/set_visibility", publicBody), (e) => e.name === "AbortError");
  assert.strictEqual(sent.filter((s) => s.realFetch).length, 0);
  assert.strictEqual(sent[0].action, "repo_visibility");
});

test("続ける：送られ、続けて同じ操作はもう止めない", async () => {
  const { win, sent } = env(() => true);
  await win.fetch("/me/sandbox/settings/set_visibility", publicBody);
  await win.fetch("/me/sandbox/settings/set_visibility", publicBody);
  assert.strictEqual(sent.filter((s) => s.realFetch).length, 2);
  assert.strictEqual(sent.filter((s) => s.action).length, 1);
});

test("関係ない通信はそのまま", async () => {
  const { win, sent } = env(() => false);
  await win.fetch("/me/sandbox/settings/description", { method: "POST", body: new URLSearchParams("description=hi") });
  await win.fetch("/me/sandbox/settings", { method: "GET" });
  assert.strictEqual(sent.filter((s) => s.realFetch).length, 2);
  assert.strictEqual(sent.filter((s) => s.action).length, 0);
});
