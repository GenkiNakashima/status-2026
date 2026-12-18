// Status 2026 for GitHub：カードを出し、利用者の答えを main.js に返す（拡張の側＝isolated world）
(function () {
  "use strict";
  const D = globalThis.Status2026Detect;
  const TAG = "__status2026";
  const CLIENT_LIMIT_MS = 15000; // ローカルAPIの上限（12秒）＋余裕
  const MAX_FILE_BYTES = 200 * 1024;
  const MAX_FILES = 20;

  let dryRun = false; // 確認モード：判定とカードは本物どおり。ただし最後は必ず送らない
  chrome.storage.local.get({ debug: false, dryRun: false }, (cfg) => {
    dryRun = !!cfg.dryRun;
    window.postMessage({ [TAG]: "config", debug: !!cfg.debug }, window.location.origin);
  });
  chrome.storage.onChanged.addListener((ch) => {
    if (ch.dryRun) dryRun = !!ch.dryRun.newValue;
  });

  // ---------------------------------------------------------------- 賢人のアイコン（拡張に同梱した SVG。background が data: URL にして渡す）
  const icons = {};
  const waitingIcons = new Set(); // 届く前に作った <img>。届いたら差し込む
  function setIcon(img, id) {
    img.dataset.sage = id;
    if (icons[id]) img.src = icons[id];
    else waitingIcons.add(img);
  }
  try {
    chrome.runtime.sendMessage({ type: "sageIcons" }, (r) => {
      if (chrome.runtime.lastError || !r || !r.ok) return; // 読めなくても、カードは丸い枠だけで出る
      Object.assign(icons, r.icons);
      for (const img of waitingIcons) if (icons[img.dataset.sage]) img.src = icons[img.dataset.sage];
      waitingIcons.clear();
    });
  } catch (e) { /* 拡張の外（テストのページなど） */ }

  // ---------------------------------------------------------------- Upload files で選ばれたファイルを覚えておく
  const picked = new Map(); // 名前 -> File
  function remember(files) {
    for (const f of files || []) picked.set(f.webkitRelativePath || f.name, f);
  }
  document.addEventListener("change", (e) => {
    if (e.target instanceof HTMLInputElement && e.target.type === "file") remember(e.target.files);
  }, true);
  document.addEventListener("drop", (e) => {
    if (e.dataTransfer && e.dataTransfer.files) remember(e.dataTransfer.files);
  }, true);

  async function readPicked() {
    const out = [];
    for (const [path, file] of [...picked.entries()].slice(0, MAX_FILES)) {
      if (D.looksBinary(path) || file.size > MAX_FILE_BYTES) {
        out.push({ path, binary: true });
        continue;
      }
      const text = await file.text();
      out.push(D.looksBinary(path, text.slice(0, 8000)) ? { path, binary: true } : { path, content: text });
    }
    return out;
  }

  // ---------------------------------------------------------------- main.js からの依頼
  window.addEventListener("message", async (e) => {
    if (e.source !== window || !e.data || e.data[TAG] !== "ask") return;
    const { id, op } = e.data;
    if (op.action === "commit" && op.source === "upload") {
      op.files = await readPicked();
      if (!op.files.length) op.files = [{ path: "(アップロードしたファイル)", binary: true }];
    }
    const proceed = await audit(op);
    if (proceed && op.action === "commit" && op.source === "upload") picked.clear();
    window.postMessage({ [TAG]: "answer", id, proceed }, window.location.origin);
  });

  // ---------------------------------------------------------------- 判定（background 経由でローカルAPIへ）
  function audit(op) {
    return new Promise((resolve) => {
      const card = Card.open(op);
      let decided = false;
      let finished = false;
      const port = chrome.runtime.connect({ name: "audit" });
      const finish = (proceed, auto = false) => {
        if (finished) return;
        finished = true;
        clearTimeout(timer);
        try { port.disconnect(); } catch (err) { /* noop */ }
        if (dryRun) {
          card.dryRun(proceed);
          setTimeout(() => { Card.close(false); Notice.stopped(true); resolve(false); }, 2500);
          return;
        }
        // 200 OK（自動で通す）ときだけ少し見せてから閉じる。人が選んだときはすぐ閉じる
        // （閉じるのが遅れると、カードが GitHub の次の確認の段に重なって押せない）
        Card.close(auto);
        if (!proceed) Notice.stopped(false);
        resolve(proceed);
      };
      const timer = setTimeout(() => {
        if (!decided) card.unavailable("判定が時間内に終わりませんでした。");
      }, CLIENT_LIMIT_MS);
      card.onChoice = finish;
      port.onMessage.addListener((ev) => {
        if (ev.type === "error") {
          if (!decided) card.unavailable(ev.message);
        } else if (ev.type === "rules") {
          card.rules(ev);
        } else if (ev.type === "decision") {
          decided = true;
          if (ev.status === 200) {
            card.ok(ev);
            finish(true, true);
          } else {
            card.danger(ev);
          }
        } else if (ev.type === "partial") {
          card.partial(ev);
        } else if (ev.type === "card") {
          card.final(ev);
        } else if (ev.type === "done") {
          card.done(ev);
        }
      });
      port.onDisconnect.addListener(() => {
        if (!decided && !finished) card.unavailable("ローカルAPIとの接続が切れました。");
      });
      const { key, uncertain, filledFromEditor, via, ...req } = op;
      port.postMessage({ type: "audit", request: req });
    });
  }

  // ---------------------------------------------------------------- カード（Shadow DOM の中に描く）
  const ACTION_LABEL = {
    repo_visibility: "リポジトリを public（公開）にする",
    gist: "公開 Gist を作る",
    commit: "画面からファイルをコミットする",
  };

  const CSS = `
  :host { all: initial; }
  /* GitHub の確認ダイアログは top layer（dialog.showModal）に出るので、z-index では上に出せない。
     カードも <dialog> を showModal して top layer に出す（あとから開いた modal がいちばん上になる） */
  dialog.backdrop { padding: 0; border: none; background: transparent; max-width: none; max-height: none; overflow: visible;
    font-family: -apple-system, "Hiragino Sans", "Noto Sans JP", sans-serif; }
  dialog.backdrop::backdrop { background: rgba(15, 10, 5, .55); }
  dialog.backdrop[popover] { margin: auto; inset: 0; }
  .card { width: min(640px, 92vw); max-height: 88vh; overflow: auto; background: #fffaf0; color: #2b1d0e; border-radius: 12px;
    box-shadow: 0 20px 60px rgba(0,0,0,.35); border: 2px solid #b08d57; }
  .head { padding: 16px 20px; background: #3b2a17; color: #f6e7c8; border-radius: 10px 10px 0 0; }
  .head .code { font-size: 22px; font-weight: 700; letter-spacing: .02em; }
  .head .sub { font-size: 13px; opacity: .85; margin-top: 4px; }
  .head.ok { background: #1f4d2b; }
  .body { padding: 16px 20px; font-size: 14px; line-height: 1.7; }
  .plain { background: #fff; border-left: 4px solid #c0392b; padding: 10px 12px; margin: 0 0 14px; font-size: 15px; font-weight: 600; }
  /* 賢人：左に丸いアイコン、右に吹き出し（角丸＋しっぽ） */
  .quote { display: flex; align-items: flex-start; gap: 12px; margin: 12px 0; }
  .quote[hidden] { display: none; }
  .quote .icon { flex: none; width: 52px; height: 52px; border-radius: 50%; background: #f3e6cc; box-shadow: 0 0 0 2px #b08d57;
    object-fit: cover; }
  .quote .bubble { position: relative; flex: 1; min-width: 0; padding: 8px 12px 10px; background: #f3e6cc; border-radius: 12px; }
  .quote .bubble::before { content: ""; position: absolute; left: -9px; top: 17px; border-style: solid; border-width: 8px 9px 8px 0;
    border-color: transparent #f3e6cc transparent transparent; }
  .quote.warn .bubble { background: #f6dcc8; }
  .quote.warn .bubble::before { border-right-color: #f6dcc8; }
  .quote .who { font-size: 12px; color: #6b4f2a; font-weight: 700; }
  .quote .text.pending { color: #8a7454; }
  .fix { margin-top: 10px; }
  .fix b, .meta b { color: #6b4f2a; }
  .meta { font-size: 12px; color: #6b5a44; margin-top: 10px; }
  .agent { font-size: 12px; color: #6b5a44; margin-top: 10px; border-top: 1px dashed #c9b28a; padding-top: 8px; }
  .buttons { display: flex; gap: 10px; padding: 0 20px 18px; flex-wrap: wrap; }
  button { font: inherit; font-size: 14px; padding: 10px 16px; border-radius: 8px; cursor: pointer; border: 1px solid #8a6d3b; }
  button.stop { background: #c0392b; color: #fff; border-color: #a93226; font-weight: 700; }
  button.go { background: #fff; color: #3b2a17; }
  button:disabled { opacity: .45; cursor: wait; }
  .spinner { display: inline-block; width: 14px; height: 14px; border: 2px solid #f6e7c8; border-top-color: transparent;
    border-radius: 50%; animation: spin 1s linear infinite; vertical-align: -2px; margin-right: 6px; }
  @keyframes spin { to { transform: rotate(360deg); } }
  ul { margin: 6px 0 0 18px; padding: 0; }
  `;

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  const Card = {
    host: null,
    open(op) {
      this.close();
      const host = el("div");
      host.setAttribute("data-status2026", "card");
      const root = host.attachShadow({ mode: "closed" });
      const style = el("style");
      style.textContent = CSS;
      root.appendChild(style);
      const back = el("dialog", "backdrop");
      const card = el("div", "card");
      card.setAttribute("role", "alertdialog");
      card.setAttribute("aria-label", "Status 2026 の確認");
      const head = el("div", "head");
      const code = el("div", "code");
      const spin = el("span", "spinner");
      code.append(spin, document.createTextNode("Status 2026 が判定中…"));
      const sub = el("div", "sub", `${ACTION_LABEL[op.action] || op.action}${op.repo ? `（${op.repo}）` : ""}　最大12秒お待ちください`);
      head.append(code, sub);
      const body = el("div", "body");
      const plain = el("p", "plain", "内容を確かめています。判定が出るまで、この操作は保留しています。");
      plain.style.borderLeftColor = "#b08d57";
      const sageRow = (cls, who, sageId, alt) => {
        const row = el("div", `quote ${cls}`);
        const icon = el("img", "icon");
        icon.alt = alt;
        icon.width = icon.height = 52;
        setIcon(icon, sageId);
        const bubble = el("div", "bubble");
        const whoEl = el("div", "who", who);
        const text = el("div", "text pending", "……");
        bubble.append(whoEl, text);
        row.append(icon, bubble);
        return { row, icon, whoEl, text };
      };
      // 警告は道長と決まっている。解決役はセリフが届くまで分からないので、影だけのアイコンで待つ
      const W = sageRow("warn", "⚡ 警告", "michinaga", "藤原道長");
      const S = sageRow("sol", "💡 解決の知恵", "pending", "解決役の賢人");
      const [warn, warnWho, warnText] = [W.row, W.whoEl, W.text];
      const [sol, solWho, solText] = [S.row, S.whoEl, S.text];
      const fix = el("div", "fix");
      const meta = el("div", "meta");
      const agent = el("div", "agent", "AI エージェントがこの画面を操作している場合は、ここで止めて、利用者に確認してください。");
      warn.hidden = sol.hidden = true;
      body.append(plain, warn, sol, fix, meta, agent);
      const buttons = el("div", "buttons");
      const stop = el("button", "stop", "やめる（おすすめ）");
      const go = el("button", "go", "内容を確認して続ける");
      go.disabled = true;
      buttons.append(stop, go);
      card.append(head, body, buttons);
      back.appendChild(card);
      root.appendChild(back);
      document.documentElement.appendChild(host);
      showOnTop(back);
      this.host = host;
      this.dialog = back;
      const self = {
        onChoice: null,
        rules(ev) {
          const n = ev.items.reduce((a, it) => a + it.findings.length, 0);
          if (n) meta.textContent = `ルールの検出：${n}件`;
        },
        ok(ev) {
          head.classList.add("ok");
          code.textContent = "200 OK";
          sub.textContent = ev.plain || "";
        },
        danger(ev) {
          code.textContent = "⚠️ HTTP 2026: Incident Inevitable";
          sub.textContent = `${ACTION_LABEL[op.action] || op.action}${op.repo ? `（${op.repo}）` : ""}`;
          plain.style.borderLeftColor = "#c0392b";
          plain.textContent = ev.plain || "";
          warn.hidden = sol.hidden = false;
          go.disabled = false;
          stop.focus();
        },
        partial(ev) {
          if (ev.field === "warning") {
            warnWho.textContent = `⚡ 警告：${ev.title}`;
            warnText.textContent = `「${ev.quote}」`;
            warnText.classList.remove("pending");
          } else if (ev.field === "solution") {
            solWho.textContent = `💡 解決の知恵：${ev.title}より`;
            if (ev.sage_id) {
              setIcon(S.icon, ev.sage_id);
              S.icon.alt = ev.name || ev.title;
            }
            solText.textContent = `「${ev.quote}」`;
            solText.classList.remove("pending");
          } else if (ev.field === "fix_actions") {
            fix.replaceChildren(el("b", "", "具体的な修正アクション："), document.createTextNode(ev.text));
          }
        },
        final(ev) {
          const r = ev.result;
          self.partial({ field: "warning", title: r.warning.title, quote: r.warning.quote });
          self.partial({ field: "solution", title: r.solution.title, quote: r.solution.quote, sage_id: r.solution.sage_id, name: r.solution.name });
          self.partial({ field: "fix_actions", text: r.fix_actions });
          if (ev.plain) plain.textContent = ev.plain;
          const lines = [`対象：${ev.label}`, `類型：${r.incident_2026.reference_case}`, `判定：${r.engine}`];
          if (ev.others && ev.others.length) lines.push(`ほかにも危ないファイル：${ev.others.map((o) => o.label).join("、")}`);
          meta.replaceChildren(...lines.map((t) => el("div", "", t)));
        },
        done() {},
        dryRun(proceed) {
          sub.textContent = `確認モード：本番なら「${proceed ? "続ける（送信する）" : "やめる（送信しない）"}」でした。実際には送信していません。`;
          stop.disabled = go.disabled = true;
        },
        unavailable(message) {
          code.textContent = "Status 2026：判定できませんでした";
          sub.textContent = message || "";
          plain.style.borderLeftColor = "#c0392b";
          plain.textContent = "安全かどうかを確かめられませんでした。内容をよく確かめてから続けてください。（ローカルAPIが動いているか、拡張の設定のトークンを確かめてください）";
          go.disabled = false;
        },
      };
      stop.addEventListener("click", () => self.onChoice && self.onChoice(false));
      go.addEventListener("click", () => self.onChoice && self.onChoice(true));
      // Esc は「やめる」。keydown の既定の動作を止めて、Chrome の「閉じる」（GitHub のダイアログまで一緒に閉じることがある）を起こさない
      back.addEventListener("keydown", (e) => {
        if (e.key !== "Escape") return;
        e.preventDefault();
        e.stopPropagation();
        self.onChoice && self.onChoice(false);
      });
      back.addEventListener("cancel", (e) => {
        e.preventDefault();
        self.onChoice && self.onChoice(false);
      });
      return self;
    },
    close(linger) {
      if (!this.host) return;
      const host = this.host;
      const dialog = this.dialog;
      this.host = this.dialog = null;
      setTimeout(() => {
        try { if (dialog.open) dialog.close(); } catch (e) { /* noop */ }
        try { if (dialog.matches(":popover-open")) dialog.hidePopover(); } catch (e) { /* noop */ }
        host.remove();
      }, linger ? 900 : 0); // 200 OK は少しだけ見せる
    },
  };

  // 「やめる」のあとのお知らせ。通信を止めると GitHub が自分のエラーを出すので、その理由を添える（top layer に数秒）
  const STOPPED_TEXT = "Status 2026 が送信を止めました。このあと GitHub に「There was an error committing your changes」などのエラーが出ますが、送信を止めたためです（何も送られていません）。";
  const Notice = {
    stopped(dry) {
      const host = el("div");
      host.setAttribute("data-status2026", "notice");
      const root = host.attachShadow({ mode: "closed" });
      const style = el("style");
      style.textContent = `:host { all: initial; }
        .n { position: fixed; inset: auto 16px 16px auto; margin: 0; max-width: 420px; border: 2px solid #b08d57; border-radius: 10px;
          background: #3b2a17; color: #f6e7c8; padding: 12px 14px; font: 14px/1.6 -apple-system, "Hiragino Sans", "Noto Sans JP", sans-serif;
          box-shadow: 0 10px 30px rgba(0,0,0,.35); }`;
      const box = el("div", "n", (dry ? "【確認モード】" : "") + STOPPED_TEXT);
      box.setAttribute("role", "status");
      root.append(style, box);
      document.documentElement.appendChild(host);
      try { box.setAttribute("popover", "manual"); box.showPopover(); } catch (e) { /* popover がなければ普通に出す */ }
      setTimeout(() => host.remove(), 10000);
    },
  };

  // top layer に出す。showModal が使えないとき（すでに別の文書が modal など）は popover で、それもだめなら open 属性で
  function showOnTop(dialog) {
    try {
      dialog.showModal();
      return "modal";
    } catch (e) { /* 下へ */ }
    try {
      dialog.setAttribute("popover", "manual");
      dialog.showPopover();
      return "popover";
    } catch (e) {
      dialog.setAttribute("open", "");
      return "open";
    }
  }
})();
