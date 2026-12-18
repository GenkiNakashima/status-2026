"use strict";
const $ = (id) => document.getElementById(id);
chrome.storage.local.get({ port: 8790, token: "", debug: false, dryRun: false }, (cfg) => {
  $("port").value = cfg.port;
  $("token").value = cfg.token;
  $("debug").checked = cfg.debug;
  $("dryRun").checked = cfg.dryRun;
});
$("save").addEventListener("click", () => {
  const cfg = { port: Number($("port").value) || 8790, token: $("token").value.trim(), debug: $("debug").checked, dryRun: $("dryRun").checked };
  chrome.storage.local.set(cfg, () => {
    $("status").textContent = "接続を確かめています…";
    chrome.runtime.sendMessage({ type: "health" }, (r) => {
      if (!r || !r.ok) {
        $("status").textContent = `つながりません：${(r && r.error) || "不明なエラー"}`;
        return;
      }
      $("status").textContent = `${cfg.dryRun ? "【確認モード：送信しません】\n" : ""}つながりました。モデルを呼ぶ条件：${r.mode}　モデル：${r.model_disabled ? "使わない（ルールだけ）" : "使う"}　判定の上限：${r.deadline_seconds}秒\n` +
        "記録モードの切り替えは、GitHub のページを再読み込みすると反映されます。";
    });
  });
});
