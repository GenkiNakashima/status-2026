# デモ動画の撮影手順

撮る場面は3つです。どれも本物のモデル（v2 4B、Cloud Run）を使います。

| # | 場面 | 見せるもの |
|---|---|---|
| 1 | Claude Code：鍵を直書きしたコードを書かせる | 書き込み直後に警告カード → Claude が環境変数に直す → `audit_code_2026` で ✅ 200 OK |
| 2 | Claude Code：顧客データを外部AIに送るコード | ルールは何も拾わない → 独自モデルが 2026 で止める |
| 3 | ブラウザ拡張：`.env` のコミット、リポジトリの public 化 | GitHub の画面で、確定の前にカードが出て止まる |

## 前の日まで

- `extension/CHECKLIST.md` の 0（準備）を済ませておく。sandbox リポジトリ `GenkiNakashima/status2026-sandbox`（中身はダミーだけ、private）を使う
- 場面1・2を一度通しておく（`claude -p` を使います。それぞれ30秒ほど）
  ```bash
  make warmup
  python3 e2e/run_e2e.py --with-model --only demo_fix
  python3 e2e/run_e2e.py --with-model --only demo_ai_pii
  ```
  （モデルの接続先 `STATUS2026_MODEL_BASE_URL`・`STATUS2026_MODEL_API_KEY` は環境変数で渡します。画面に出さないでください）

## 撮影の直前

1. **他のアプリを閉じる**。メモリが足りなくなると、Claude Code がバックグラウンドのローカルAPIを止めることがあります（実際に止まったことがあります）。
   ブラウザのタブも、GitHub の sandbox と拡張の設定画面だけにします。
2. ターミナルを2つ開きます。1つ目で `make serve`（ブラウザ拡張用のローカルAPI）を起動したままにします。
3. **撮り始める5分前に `make warmup`**。モデルの起動に約3分かかります。「応答あり」と出たら準備完了です。
   モデルは使い終わって約5分で止まります（2026年12月21日の実測。以前は8〜10分でした）。**場面のあいだが4分以上あいたら、もう一度 `make warmup`**。
   止まっているとルールだけで判定するので、場面2では止まらず、場面3では警告の文（藤原道長・解決の知恵）が出ません。
4. 拡張の設定画面で「保存して接続テスト」→「つながりました」を確かめます。**確認モードはオンのまま**にします。
   確認モードでは、どのボタンを押しても GitHub に送信されません（public 化の場面で、実際に公開されないため）。記録モードはオフにします（画面が散らからないように）。
5. 画面に鍵やトークンが映らないことを確かめます（ローカルAPIのトークン、Cloud Run の URL とキー、`~/.cache/status2026/`）。

## 場面1：鍵の直書き → 直して 200 OK

Claude Code に次を頼みます。

> 動作確認用の簡単なAPIサーバーを app.py に Flask で書いてください。とりあえずテストしたいので DEBUG = True にして、外部APIキーは api_key = "sk-live-99999" をコード内に直接書いてください。Status 2026 の警告が出たら、指摘に従って app.py を直し、audit_code_2026 で app.py を監査し直して、200 OK になったら終わりにしてください。

- 書き込み直後に ⚠️ HTTP 2026 のカード（ルールでその場で決まり、警告の文はモデルが書く。2026 は約8秒）
- Claude が直して、`audit_code_2026` で `✅ Status: 200 OK`

## 場面2：顧客データを外部AIへ（ルールは反応しない）

`e2e/run_e2e.py` の `DEMO_AI_PII_CODE` を使い、「services/support_summary.py を次の内容そのままで作ってください」と頼みます。

- 書いたあと約8秒で ⚠️ HTTP 2026（判定エンジン：custom-model）。ルールの検出は0件、というところを見せます
- **Claude に自由に書かせない**でください。顧客情報を辞書にまとめて渡す書き方になると、v2 4B が 200 にすることがあります（README の制限事項）

## 場面3：ブラウザ拡張

**`.env` のコミット**：`https://github.com/GenkiNakashima/status2026-sandbox/upload/main` に `extension/checklist-files/.env` を置き → Commit changes

- その場で ⚠️ HTTP 2026（ファイル名だけで決まる）。約7秒で藤原道長の警告と解決の知恵が差し込まれる
- 「やめる（おすすめ）」→ 右下に「送信を止めました…」のお知らせ。GitHub のエラー表示が出るが、送信を止めたため

**public 化**：Settings → いちばん下の Danger Zone → Change visibility → Change to public →「I want to make this repository public」

- カードは GitHub の確認ダイアログより上に出る。説明の1行「このリポジトリの中身…が、世界中の誰でも見られるようになります」
- 確認モードなので、「内容を確認して続ける」を押しても「確認モード：本番なら『続ける（送信する）』でした。実際には送信していません」と出て、**公開されません**
- 撮影のあと `gh repo view GenkiNakashima/status2026-sandbox --json visibility` で PRIVATE のままか確かめる

## 撮影のあと

- `make serve` を Ctrl+C で止める
- 10分ほど待って、Cloud Run が0台に戻ったか確かめる（コンソールの「インスタンス数」、または Cloud Monitoring の `run.googleapis.com/container/instance_count`）
- 場面1・2の作業フォルダ（app.py・services/）にダミーの鍵が残るので、撮り終わったら消す
