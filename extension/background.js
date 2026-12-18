// Status 2026 for GitHub：ローカルAPI（python -m status2026.local_api）に判定を頼み、届いた順に content.js へ渡す
"use strict";

const DEFAULTS = { port: 8790, token: "", debug: false };

function settings() {
  return new Promise((resolve) => chrome.storage.local.get(DEFAULTS, resolve));
}

async function call(path, init) {
  const cfg = await settings();
  if (!cfg.token) throw new Error("拡張の設定にトークンがありません（設定画面で貼り付けてください）");
  const res = await fetch(`http://127.0.0.1:${cfg.port}${path}`, {
    ...init,
    headers: { ...(init && init.headers), Authorization: `Bearer ${cfg.token}`, "Content-Type": "application/json" },
  });
  if (!res.ok) {
    let msg = `ローカルAPIが ${res.status} を返しました`;
    try { msg += `：${(await res.json()).error}`; } catch (e) { /* noop */ }
    throw new Error(msg);
  }
  return res;
}

chrome.runtime.onConnect.addListener((port) => {
  if (port.name !== "audit") return;
  let closed = false;
  port.onDisconnect.addListener(() => { closed = true; });
  port.onMessage.addListener(async (msg) => {
    if (msg.type !== "audit") return;
    try {
      const res = await call("/v1/audit", { method: "POST", body: JSON.stringify(msg.request) });
      const reader = res.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done || closed) break;
        buf += dec.decode(value, { stream: true });
        let i;
        while ((i = buf.indexOf("\n")) >= 0) {
          const line = buf.slice(0, i).trim();
          buf = buf.slice(i + 1);
          if (line && !closed) port.postMessage(JSON.parse(line));
        }
      }
    } catch (e) {
      const message = e instanceof TypeError ? "ローカルAPIにつながりません（python -m status2026.local_api を起動してください）" : e.message;
      if (!closed) port.postMessage({ type: "error", message });
    }
  });
});

const SAGE_IDS = ["michinaga", "murasaki", "seimei", "sweyn", "pending"];
let sageIcons = null;
async function loadSageIcons() {
  if (!sageIcons) {
    const out = {};
    for (const id of SAGE_IDS) {
      const svg = await (await fetch(chrome.runtime.getURL(`images/sages/${id}.svg`))).text();
      out[id] = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
    }
    sageIcons = out;
  }
  return sageIcons;
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (msg && msg.type === "sageIcons") {
    loadSageIcons().then((icons) => reply({ ok: true, icons })).catch((e) => reply({ ok: false, error: String(e) }));
    return true;
  }
  if (msg && msg.type === "health") {
    call("/v1/health", { method: "POST", body: "{}" }) // GET だと Chrome が Origin を付けず、ローカルAPIに断られる
      .then((r) => r.json())
      .then((j) => reply({ ok: true, ...j }))
      .catch((e) => reply({ ok: false, error: e instanceof TypeError ? "ローカルAPIにつながりません" : e.message }));
    return true;
  }
  return false;
});

chrome.action.onClicked.addListener(() => chrome.runtime.openOptionsPage());
