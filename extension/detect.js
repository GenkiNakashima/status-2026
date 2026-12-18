// Status 2026 for GitHub：どの通信・どのフォーム送信が「確かめたい操作」かを見分ける（純粋な関数だけ。node のテストからも読む）
//
// GitHub の画面の作り（クラス名など）には頼らず、
//   1. ページのURLの形  2. 送り先のURLの形  3. 送る中身の項目名（visibility・gist[contents]・message など）
// で見分ける。GitHub が変わったときは、まず CONFIG を直す。
(function (root) {
  "use strict";

  const CONFIG = {
    githubHost: /^(www\.)?github\.com$/,
    // 1. リポジトリを public にする（Settings の Danger Zone）
    visibility: {
      pagePath: /^\/[^/]+\/[^/]+\/settings(\/|$)/,
      // 送る中身に visibility=public（GraphQL なら PUBLIC）があれば対象
      fieldName: /(^|[\[_.])visibility(\]|$)/i,
      publicValue: /^public$/i,
      // 通信やフォームで拾えなかったときの最後の手段：確定ボタンの文言
      buttonText: [/make this repository public/i, /このリポジトリを公開/, /リポジトリを公開する/],
    },
    // 2. 公開 Gist の作成
    gist: {
      host: /^gist\.github\.com$/,
      pagePath: /^\/(new\/?)?$|^\/[^/]+\/?$/,
      contentsField: /^gist\[contents\]\[\]\[(name|value)\]$/,
      publicField: /^gist\[public\]$/,
      publicButton: /create public gist|公開.*gist|public gist/i,
      secretButton: /create secret gist|secret gist|シークレット/i,
    },
    // 3. 画面からのコミット
    commit: {
      uploadPage: /^\/([^/]+)\/([^/]+)\/upload\/(.+)$/,
      editorPage: /^\/([^/]+)\/([^/]+)\/(new|edit)\/(.+)$/,
      // ファイルを置く前の下準備（アップロード先の発行など）は止めない
      ignoreUrl: /\/upload\/policies|\/preview|\/render|\/markdown|\/_private\/|\/collector|\/stats|\/check|\/validate|\/suggestions|\/autocomplete/i,
      messageField: /^(message|commit_message|commitMessage|commit_summary|summary|commit-message)$/i,
      contentField: /^(value|content|contents|fileContent|file_content|newContent|text)$/i,
      pathField: /^(filename|new_filename|path|filePath|file_path|newPath|fileName)$/i,
      manifestField: /manifest/i,
      commitButton: /commit (changes|new file)|propose (changes|new file)|変更をコミット|コミット/i,
    },
  };

  // ---------------------------------------------------------------- 中身を [名前, 値] の並びにする
  function flattenJson(obj, prefix, out) {
    if (obj === null || obj === undefined) return out;
    if (Array.isArray(obj)) {
      obj.forEach((v) => flattenJson(v, prefix, out));
    } else if (typeof obj === "object") {
      for (const [k, v] of Object.entries(obj)) {
        if (v !== null && typeof v === "object") flattenJson(v, k, out);
        else out.push([k, v === undefined ? "" : String(v)]);
      }
    } else {
      out.push([prefix || "", String(obj)]);
    }
    return out;
  }

  // body: string（JSON・x-www-form-urlencoded）・URLSearchParams・FormData・[名前,値]の配列
  function parseBody(body) {
    if (body === null || body === undefined) return { fields: [], json: null };
    if (Array.isArray(body)) return { fields: body.map(([k, v]) => [String(k), typeof v === "string" ? v : ""]), json: null };
    if (typeof URLSearchParams !== "undefined" && body instanceof URLSearchParams) return { fields: [...body.entries()], json: null };
    if (typeof FormData !== "undefined" && body instanceof FormData) {
      return { fields: [...body.entries()].map(([k, v]) => [k, typeof v === "string" ? v : ""]), json: null };
    }
    if (typeof body === "string") {
      const t = body.trim();
      if (t.startsWith("{") || t.startsWith("[")) {
        try {
          const json = JSON.parse(t);
          return { fields: flattenJson(json, "", []), json };
        } catch (e) { /* JSON でなければ下へ */ }
      }
      if (/^[^=&\s]+=/.test(t)) {
        try { return { fields: [...new URLSearchParams(t).entries()], json: null }; } catch (e) { /* noop */ }
      }
    }
    return { fields: [], json: null };
  }

  function first(fields, re) {
    const hit = fields.find(([k, v]) => re.test(k) && typeof v === "string");
    return hit ? hit[1] : undefined;
  }

  function repoOf(pathname) {
    const m = /^\/([^/]+)\/([^/]+)/.exec(pathname || "");
    return m ? `${m[1]}/${m[2]}` : "";
  }

  // ---------------------------------------------------------------- 見分ける
  // req: { method, url, pageUrl, body（parseBody の結果）, submitter: {name, value, text} | null }
  // 返り値：確かめる操作（op）か null
  function classify(req) {
    const method = String(req.method || "GET").toUpperCase();
    if (!["POST", "PUT", "PATCH"].includes(method)) return null;
    let url, page;
    try {
      page = new URL(req.pageUrl);
      url = new URL(req.url || req.pageUrl, req.pageUrl);
    } catch (e) {
      return null;
    }
    if (url.host !== page.host) return null; // 外（S3 へのアップロードなど）は見ない
    const fields = (req.body && req.body.fields) || [];
    const sub = req.submitter || null;

    // --- 2. Gist
    if (CONFIG.gist.host.test(page.host)) {
      const names = fields.filter(([k]) => /\[name\]$/.test(k) && CONFIG.gist.contentsField.test(k)).map(([, v]) => v);
      const values = fields.filter(([k]) => /\[value\]$/.test(k) && CONFIG.gist.contentsField.test(k)).map(([, v]) => v);
      let files = values.map((content, i) => ({ path: names[i] || `gistfile${i + 1}.txt`, content }));
      // JSON で送る形（files: {"a.py": {content: ...}}）
      if (!files.length && req.body && req.body.json && req.body.json.files && typeof req.body.json.files === "object") {
        files = Object.entries(req.body.json.files).map(([name, f]) => ({ path: name, content: (f && f.content) || "" }));
      }
      if (!files.length) return null;
      let isPublic = null;
      const pf = first(fields, CONFIG.gist.publicField);
      if (pf !== undefined) isPublic = /^(1|true|on)$/i.test(pf);
      if (sub && sub.name && CONFIG.gist.publicField.test(sub.name)) isPublic = /^(1|true|on)$/i.test(sub.value || "");
      if (req.body && req.body.json && typeof req.body.json.public === "boolean") isPublic = req.body.json.public;
      if (isPublic === null && sub && sub.text) {
        if (CONFIG.gist.secretButton.test(sub.text)) isPublic = false;
        else if (CONFIG.gist.publicButton.test(sub.text)) isPublic = true;
      }
      if (isPublic === false) return null; // secret gist は確かめない
      return {
        action: "gist", public: true, uncertain: isPublic === null,
        description: first(fields, /^gist\[description\]$|^description$/) || "",
        files, key: `gist:${files.map((f) => f.path).join(",")}`,
      };
    }

    if (!CONFIG.githubHost.test(page.host)) return null;

    // --- 1. public への変更
    const vis = fields.find(([k, v]) => CONFIG.visibility.fieldName.test(k) && CONFIG.visibility.publicValue.test(v));
    if (vis && (CONFIG.visibility.pagePath.test(page.pathname) || /graphql|\/settings/i.test(url.pathname))) {
      const repo = repoOf(CONFIG.visibility.pagePath.test(page.pathname) ? page.pathname : url.pathname);
      return { action: "repo_visibility", repo, to: "public", key: `visibility:${repo}` };
    }

    // --- 3. コミット
    if (CONFIG.commit.ignoreUrl.test(url.pathname)) return null;
    const up = CONFIG.commit.uploadPage.exec(page.pathname);
    const hasMessage = first(fields, CONFIG.commit.messageField) !== undefined ||
      !!(sub && sub.text && CONFIG.commit.commitButton.test(sub.text));
    if (up) {
      if (!hasMessage && !fields.some(([k]) => CONFIG.commit.manifestField.test(k))) return null;
      return { action: "commit", source: "upload", repo: `${up[1]}/${up[2]}`, branch: up[3].split("/")[0],
               files: [], key: `upload:${up[1]}/${up[2]}` };
    }
    const ed = CONFIG.commit.editorPage.exec(page.pathname);
    if (ed && hasMessage) {
      const content = first(fields, CONFIG.commit.contentField);
      if (content === undefined) return null;
      const rest = ed[4].split("/");
      let path = first(fields, CONFIG.commit.pathField);
      if (!path) path = ed[3] === "edit" ? rest.slice(1).join("/") : "(新しいファイル)";
      else if (ed[3] === "new" && rest.length > 1 && !path.includes("/")) path = rest.slice(1).join("/") + "/" + path;
      return { action: "commit", source: ed[3] === "new" ? "new_file" : "editor", repo: `${ed[1]}/${ed[2]}`,
               branch: rest[0], files: [{ path, content }], key: `commit:${ed[1]}/${ed[2]}:${path}` };
    }
    return null;
  }

  // 通信やフォームで拾えなかったときのボタン（public への変更の確定ボタンだけ）
  function classifyButton(text, pageUrl) {
    let page;
    try { page = new URL(pageUrl); } catch (e) { return null; }
    if (!CONFIG.githubHost.test(page.host) || !CONFIG.visibility.pagePath.test(page.pathname)) return null;
    const t = String(text || "").replace(/\s+/g, " ").trim();
    if (!CONFIG.visibility.buttonText.some((re) => re.test(t))) return null;
    const repo = repoOf(page.pathname);
    return { action: "repo_visibility", repo, to: "public", key: `visibility:${repo}`, via: "button" };
  }

  // どのページで見張るか（それ以外のページでは何もしない）
  function watchedPage(pageUrl) {
    let page;
    try { page = new URL(pageUrl); } catch (e) { return false; }
    if (CONFIG.gist.host.test(page.host)) return true;
    return CONFIG.visibility.pagePath.test(page.pathname) || CONFIG.commit.uploadPage.test(page.pathname) ||
      CONFIG.commit.editorPage.test(page.pathname);
  }

  // テキストでないファイルの見分け（先頭に NUL がある・画像など）
  function looksBinary(name, sample) {
    if (/\.(png|jpe?g|gif|webp|ico|pdf|zip|gz|tgz|jar|exe|dll|so|dylib|woff2?|ttf|mp[34]|mov|psd|xlsx?|docx?|pptx?)$/i.test(name)) return true;
    return typeof sample === "string" && sample.indexOf("\u0000") !== -1;
  }

  const api = { CONFIG, parseBody, classify, classifyButton, watchedPage, looksBinary, flattenJson };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.Status2026Detect = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
