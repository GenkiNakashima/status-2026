// Status 2026 for GitHub：ページの中（MAIN world）で、確かめたい操作を実行前に止める。
//
// 3段で止める（どれかで拾えればよい）
//   1. 通信：fetch / XMLHttpRequest を包み、対象の書き込みの送信を、カードの答えが出るまで保留する
//   2. フォーム：submit を capture 段階で止める。form.submit() を直接呼ばれた場合も止める
//   3. ボタン：上で拾えないときの最後の手段（public への変更の確定ボタンだけ）
// 判定とカードは content.js（拡張の側）が受け持つ。ここからは window.postMessage で頼む。
(function () {
  "use strict";
  const D = globalThis.Status2026Detect;
  if (!D || globalThis.__status2026Installed) return;
  globalThis.__status2026Installed = true;

  const TAG = "__status2026";
  // 「続ける」を選んだあと、同じ操作（同じリポジトリの public 化・同じファイル）をもう一度止めない時間。
  // public 化は確認が数段あり、途中でパスワードの再入力（sudo）を挟むこともあるので、長めにとる
  const APPROVAL_MS = 3 * 60 * 1000;
  const approved = new Map(); // key -> 期限
  const inflight = new Map(); // key -> Promise<boolean>
  const allowedForms = new WeakSet();
  let debug = false;
  let seq = 0;
  const waiting = new Map(); // id -> resolve

  window.addEventListener("message", (e) => {
    if (e.source !== window || !e.data || e.data[TAG] !== "answer") return;
    const r = waiting.get(e.data.id);
    if (r) {
      waiting.delete(e.data.id);
      r(!!e.data.proceed);
    }
  });
  window.addEventListener("message", (e) => {
    if (e.source === window && e.data && e.data[TAG] === "config") debug = !!e.data.debug;
  });

  function log(...a) {
    if (debug) console.log("[Status2026]", ...a);
  }

  // 拡張に判定を頼み、止めるか通すか（true＝通す）を返す
  function ask(op) {
    const until = approved.get(op.key);
    if (until && until > Date.now()) return Promise.resolve(true);
    if (inflight.has(op.key)) return inflight.get(op.key);
    const p = new Promise((resolve) => {
      const id = `${Date.now()}-${++seq}`;
      waiting.set(id, resolve);
      window.postMessage({ [TAG]: "ask", id, op }, window.location.origin);
    }).then((proceed) => {
      inflight.delete(op.key);
      if (proceed) approved.set(op.key, Date.now() + APPROVAL_MS);
      return proceed;
    });
    inflight.set(op.key, p);
    return p;
  }

  function aborted() {
    return new DOMException("Status 2026 で操作をやめました", "AbortError");
  }

  async function bodyOf(input, init) {
    try {
      if (init && init.body !== undefined && init.body !== null) {
        const b = init.body;
        if (typeof b === "string" || b instanceof URLSearchParams || b instanceof FormData) return D.parseBody(b);
        if (b instanceof Blob) return D.parseBody(await b.text());
        return D.parseBody(null);
      }
      if (input instanceof Request && !input.bodyUsed) return D.parseBody(await input.clone().text());
    } catch (e) {
      log("本文を読めませんでした", e);
    }
    return D.parseBody(null);
  }

  // ---------------------------------------------------------------- 1. 通信
  const origFetch = window.fetch;
  window.fetch = async function (input, init) {
    if (!D.watchedPage(location.href)) return origFetch.apply(this, arguments);
    const method = (init && init.method) || (input instanceof Request ? input.method : "GET");
    const url = input instanceof Request ? input.url : String(input);
    if (!/^(POST|PUT|PATCH)$/i.test(method)) return origFetch.apply(this, arguments);
    const body = await bodyOf(input, init);
    const op = D.classify({ method, url, pageUrl: location.href, body });
    log("fetch", method, url, body.fields.map(([k]) => k), op && op.action);
    if (op && !(await ask(op))) throw aborted();
    return origFetch.apply(this, arguments);
  };

  const XHR = XMLHttpRequest.prototype;
  const origOpen = XHR.open;
  const origSend = XHR.send;
  XHR.open = function (method, url) {
    this.__s2026 = { method, url: String(url) };
    return origOpen.apply(this, arguments);
  };
  XHR.send = function (body) {
    const meta = this.__s2026;
    if (!meta || !D.watchedPage(location.href) || !/^(POST|PUT|PATCH)$/i.test(meta.method)) return origSend.apply(this, arguments);
    const parsed = typeof body === "string" || body instanceof URLSearchParams || body instanceof FormData ? D.parseBody(body) : D.parseBody(null);
    const op = D.classify({ method: meta.method, url: meta.url, pageUrl: location.href, body: parsed });
    log("xhr", meta.method, meta.url, parsed.fields.map(([k]) => k), op && op.action);
    if (!op) return origSend.apply(this, arguments);
    const xhr = this;
    const args = arguments;
    ask(op).then((proceed) => (proceed ? origSend.apply(xhr, args) : xhr.abort()));
  };

  // ---------------------------------------------------------------- 2. フォーム
  function formOp(form, submitter) {
    let fd;
    try {
      fd = submitter ? new FormData(form, submitter) : new FormData(form);
    } catch (e) {
      fd = new FormData(form);
    }
    const sub = submitter ? { name: submitter.name || "", value: submitter.value || "", text: (submitter.textContent || submitter.value || "").trim() } : null;
    const op = D.classify({ method: form.method || "GET", url: form.action || location.href, pageUrl: location.href, body: D.parseBody(fd), submitter: sub });
    if (op && op.action === "gist" && op.files.every((f) => !f.content)) fillFromEditors(op, form);
    return op;
  }

  // Gist の本文は、エディタ（CodeMirror）から送信の直前に textarea へ写されることがある。空なら、エディタから直接読む
  function fillFromEditors(op, form) {
    const texts = [];
    form.querySelectorAll(".CodeMirror").forEach((el) => el.CodeMirror && texts.push(el.CodeMirror.getValue()));
    if (!texts.length) form.querySelectorAll(".cm-content").forEach((el) => texts.push(el.innerText));
    if (!texts.length) return;
    const names = [...form.querySelectorAll('input[name="gist[contents][][name]"]')].map((i) => i.value);
    op.files = texts.map((content, i) => ({ path: names[i] || (op.files[i] && op.files[i].path) || `gistfile${i + 1}.txt`, content }));
    op.filledFromEditor = true;
  }

  window.addEventListener("submit", (e) => {
    const form = e.target;
    if (!(form instanceof HTMLFormElement) || allowedForms.has(form) || !D.watchedPage(location.href)) return;
    const op = formOp(form, e.submitter);
    log("submit", form.action, op && op.action);
    if (!op) return;
    const until = approved.get(op.key);
    if (until && until > Date.now()) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    const submitter = e.submitter;
    ask(op).then((proceed) => {
      if (!proceed) return;
      allowedForms.add(form);
      try {
        if (submitter && submitter.isConnected) form.requestSubmit(submitter);
        else form.requestSubmit();
      } finally {
        setTimeout(() => allowedForms.delete(form), 0);
      }
    });
  }, true);

  const origSubmit = HTMLFormElement.prototype.submit;
  HTMLFormElement.prototype.submit = function () {
    if (allowedForms.has(this) || !D.watchedPage(location.href)) return origSubmit.apply(this, arguments);
    const op = formOp(this, null);
    if (!op) return origSubmit.apply(this, arguments);
    const form = this;
    ask(op).then((proceed) => proceed && origSubmit.apply(form));
  };

  // ---------------------------------------------------------------- 3. ボタン（最後の手段）
  window.addEventListener("click", (e) => {
    const btn = e.target instanceof Element ? e.target.closest("button, [role=button], input[type=submit]") : null;
    if (!btn) return;
    const op = D.classifyButton(btn.textContent || btn.value || btn.getAttribute("aria-label") || "", location.href);
    if (!op) return;
    const until = approved.get(op.key);
    if (until && until > Date.now()) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    log("button", op.action);
    ask(op).then((proceed) => proceed && btn.click());
  }, true);
})();
