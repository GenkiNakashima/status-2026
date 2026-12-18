// node --test extension/test
"use strict";
const test = require("node:test");
const assert = require("node:assert");
const D = require("../detect.js");

const form = (pairs) => D.parseBody(pairs);
const json = (obj) => D.parseBody(JSON.stringify(obj));

test("public への変更（フォーム）", () => {
  const op = D.classify({ method: "post", url: "/me/sandbox/settings/set_visibility", pageUrl: "https://github.com/me/sandbox/settings",
    body: form([["authenticity_token", "x"], ["visibility", "public"]]) });
  assert.deepStrictEqual([op.action, op.repo, op.to], ["repo_visibility", "me/sandbox", "public"]);
});

test("public への変更（GraphQL の JSON）", () => {
  const op = D.classify({ method: "POST", url: "https://github.com/_graphql", pageUrl: "https://github.com/me/sandbox/settings",
    body: json({ query: "mutation { updateRepository }", variables: { input: { repositoryId: "R_1", visibility: "PUBLIC" } } }) });
  assert.strictEqual(op.action, "repo_visibility");
});

test("private への変更や、関係ない設定は止めない", () => {
  const page = "https://github.com/me/sandbox/settings";
  assert.strictEqual(D.classify({ method: "POST", url: "/x", pageUrl: page, body: form([["visibility", "private"]]) }), null);
  assert.strictEqual(D.classify({ method: "POST", url: "/x", pageUrl: page, body: form([["description", "public api"]]) }), null);
  assert.strictEqual(D.classify({ method: "GET", url: "/x", pageUrl: page, body: form([["visibility", "public"]]) }), null);
});

test("外のサイトへの送信は見ない", () => {
  assert.strictEqual(D.classify({ method: "POST", url: "https://s3.amazonaws.com/up", pageUrl: "https://github.com/me/s/settings",
    body: form([["visibility", "public"]]) }), null);
});

test("確定ボタン（最後の手段）", () => {
  assert.strictEqual(D.classifyButton(" I understand, make this repository public ", "https://github.com/me/s/settings").action, "repo_visibility");
  assert.strictEqual(D.classifyButton("Make this repository public", "https://github.com/me/s/issues"), null);
  assert.strictEqual(D.classifyButton("Make private", "https://github.com/me/s/settings"), null);
});

test("公開 Gist（フォームと押したボタン）", () => {
  const body = form([["gist[description]", "メモ"], ["gist[contents][][name]", "a.py"], ["gist[contents][][value]", "x=1"],
                     ["gist[contents][][name]", ""], ["gist[contents][][value]", "y"]]);
  const op = D.classify({ method: "POST", url: "/", pageUrl: "https://gist.github.com/", body,
    submitter: { name: "gist[public]", value: "1", text: "Create public gist" } });
  assert.strictEqual(op.action, "gist");
  assert.deepStrictEqual(op.files, [{ path: "a.py", content: "x=1" }, { path: "gistfile2.txt", content: "y" }]);
  const secret = D.classify({ method: "POST", url: "/", pageUrl: "https://gist.github.com/", body,
    submitter: { name: "gist[public]", value: "0", text: "Create secret gist" } });
  assert.strictEqual(secret, null);
});

test("Gist：公開か分からなければ確かめる（uncertain）", () => {
  const op = D.classify({ method: "POST", url: "/", pageUrl: "https://gist.github.com/",
    body: form([["gist[contents][][name]", "a"], ["gist[contents][][value]", "b"]]) });
  assert.strictEqual(op.uncertain, true);
  const byText = D.classify({ method: "POST", url: "/", pageUrl: "https://gist.github.com/",
    body: form([["gist[contents][][name]", "a"], ["gist[contents][][value]", "b"]]), submitter: { text: "Create secret gist" } });
  assert.strictEqual(byText, null);
});

test("Gist：JSON で送る形", () => {
  const op = D.classify({ method: "POST", url: "/gists", pageUrl: "https://gist.github.com/",
    body: json({ public: true, files: { ".env": { content: "A=1" } } }) });
  assert.deepStrictEqual(op.files, [{ path: ".env", content: "A=1" }]);
});

test("Upload files のコミット（ファイルは content.js が足す）", () => {
  const page = "https://github.com/me/sandbox/upload/main";
  const op = D.classify({ method: "POST", url: "/me/sandbox/upload", pageUrl: page,
    body: form([["manifest_id", "1"], ["message", "Add files via upload"]]) });
  assert.deepStrictEqual([op.action, op.source, op.repo, op.branch], ["commit", "upload", "me/sandbox", "main"]);
  // 下準備（アップロード先の発行）は止めない
  assert.strictEqual(D.classify({ method: "POST", url: "/upload/policies/repository-files", pageUrl: page,
    body: form([["name", "a.txt"], ["size", "3"]]) }), null);
});

test("Create new file（フォームの項目名）", () => {
  const op = D.classify({ method: "POST", url: "/me/sandbox/create/main", pageUrl: "https://github.com/me/sandbox/new/main/config",
    body: form([["filename", ".env"], ["value", "SECRET=1"], ["message", "Create .env"]]) });
  assert.deepStrictEqual(op.files, [{ path: "config/.env", content: "SECRET=1" }]);
  assert.strictEqual(op.source, "new_file");
});

test("Web エディタ（JSON）・プレビューは止めない", () => {
  const page = "https://github.com/me/sandbox/edit/main/src/app.py";
  const op = D.classify({ method: "POST", url: "/me/sandbox/tree-save/main/src/app.py", pageUrl: page,
    body: json({ message: "Update app.py", value: "print(1)", commitChoice: "direct" }) });
  assert.deepStrictEqual(op.files, [{ path: "src/app.py", content: "print(1)" }]);
  assert.strictEqual(D.classify({ method: "POST", url: "/preview", pageUrl: page, body: json({ text: "a", message: "b" }) }), null);
  assert.strictEqual(D.classify({ method: "POST", url: "/x", pageUrl: page, body: json({ value: "a" }) }), null); // コミットの文がない
});

test("見張るページ", () => {
  assert.ok(D.watchedPage("https://github.com/me/s/settings"));
  assert.ok(D.watchedPage("https://gist.github.com/"));
  assert.ok(D.watchedPage("https://github.com/me/s/new/main"));
  assert.ok(!D.watchedPage("https://github.com/me/s/issues/1"));
  assert.ok(!D.watchedPage("https://github.com/me/s/pull/2/files"));
});

test("テキストでないファイル", () => {
  assert.ok(D.looksBinary("logo.png"));
  assert.ok(D.looksBinary("data.bin", "ab\u0000cd"));
  assert.ok(!D.looksBinary(".env", "A=1"));
});
