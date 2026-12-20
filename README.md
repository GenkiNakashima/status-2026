# ⚠️ Status: 2026 — Incident Inevitable (`2 × 1013`)

Adaptionで学習した**独自モデル**が、開発時のコードと運用時の操作を監査し、
危険なものを見つけると「2026年の実インシデント」と「1013年の賢人たち」の言葉で警告する Claude Code プラグインです。

- **開発時（BUILD_TIME）**：コードや設定ファイルを書いた直後に `audit_code_2026`
- **操作時（RUNTIME_ACTION）**：共有リンク発行・権限変更・一斉送信・顧客データの外部送信の直前に `audit_operation_2026`
- **GitHub の画面**：リポジトリの public 化、公開 Gist、画面からのコミットの直前に、Chrome 拡張が同じカードを出す

## 要点

| | ルールだけ | 独自モデル（v2 4B） |
|---|---|---|
| **手書きテスト**（実際の書き方に寄せて手で書いた50件） | 58% | **90%** |
| **AIでないと解けないケース**（ルールが反応しない危険と、ルールが反応するが安全なもの、151件） | 9% | **81%** |

判定（2026／200）の正解率。待ち時間は、安全（200）なら約2秒、危険（2026）なら約8秒です（詳しくは「[1. 独自モデルを作る](#1-独自モデルを作るadaption)」）。

- **動画**：[デモ動画（YouTube）](https://youtu.be/Sp9_eBkeTDo)
- **カードの例**（ブラウザ拡張。`.env` を GitHub の画面からコミットしようとしたところ。セリフは v2 4B の実際の出力、後ろの GitHub の画面は再現したもの）

![Status 2026 の警告カード](docs/images/card-extension.png)

---

## コンセプト：なぜ「1013年（摂関政治の準備期）」なのか？

$2026 = 2 \times 1013$ から導かれる **1013年（長和2年）** は、藤原道長が1016年の摂政就任（摂関政治の完成）に向けて、外戚としての基盤と外堀を固めていた<b>「本番（頂点）に向けた準備段階の年」</b>です。

この歴史的文脈は、現代のセキュリティ事故の2大要因と驚くほど重なります。

1. **「本番前の準備段階」の油断**：開発者が「テスト環境だから」「リリース前の仮実装だから」と認証や権限設定を甘くする隙。開発環境の脆弱性から本番まで入られた ZOZO（開発環境経由）の不正アクセスと、外部共有システムの設定の不備で利用者の情報が他の利用者から見えたコマツの事例（攻撃ではなく設定の誤り）。
2. **「外戚（外部連携）」からの侵食**：天皇（本体システム）を直接攻めるのではなく、外戚・身内（外部SaaS・委託先・共有リンク）という周辺から中枢を握る摂関政治の構造そのもの（KARTE連鎖〈楽天証券・ZOZO・日経ほか〉・アララ、ユナイテッドアローズ類型）。

本プラグインでは、まさに準備の真っ最中にいた1013年の藤原道長をはじめとする平安の賢人たちが、<b>「その準備の甘さが2026年の大事件を招く」</b>と現代の開発者・ユーザーに痛烈な戒めを与えます。

### 警告カード（2人の賢人）

藤原道長が**警告役**、ほかの賢人が**解決役**を務めます。

<table>
<tr><td width="64" valign="top"><img src="docs/images/sages/michinaga.svg" width="56" height="56" alt="藤原道長"></td><td><b>⚡ 警告：藤原道長</b>（1013年・摂関政治準備期）<br>すべての類型で、まず道長が叱ります。</td></tr>
<tr><td width="64" valign="top"><img src="docs/images/sages/murasaki.svg" width="56" height="56" alt="紫式部"></td><td><b>💡 解決：紫式部</b>（1013年・平安京）<br>テスト設定・アクセス制御、共有リンク、権限変更、一斉送信</td></tr>
<tr><td width="64" valign="top"><img src="docs/images/sages/seimei.svg" width="56" height="56" alt="安倍晴明"></td><td><b>💡 解決：安倍晴明</b>（陰陽師・平安京）<br>秘密情報、インジェクション、弱い認証</td></tr>
<tr><td width="64" valign="top"><img src="docs/images/sages/sweyn.svg" width="56" height="56" alt="スヴェン1世"></td><td><b>💡 解決：スヴェン1世</b>（1013年・イングランド制圧）<br>外部SaaS・Webhook連携、顧客データの持ち出し</td></tr>
</table>

次の例は、`DEBUG = True` と `api_key = "sk-live-99999"`（ダミー）を直書きした Flask のファイルを、採用中の v2 4B で監査して実際に出たカードです（2026年12月18日）。

> **⚠️ HTTP 2026: Incident Inevitable (`2 × 1013`)**　検知フェーズ：BUILD_TIME（開発時コード監査）

<table>
<tr><td width="64" valign="top"><img src="docs/images/sages/michinaga.svg" width="56" height="56" alt="藤原道長"></td><td><b>⚡ 警告：藤原道長（1013年・摂関政治準備期）</b><br>「鍵を文机の上に置き忘れたまま、屋敷を留守にするつもりか！プレイド（KARTE）の例を、他人事と思うでない。」</td></tr>
<tr><td width="64" valign="top"><img src="docs/images/sages/seimei.svg" width="56" height="56" alt="安倍晴明"></td><td><b>💡 解決の知恵：安倍晴明（陰陽師・平安京）より</b><br>「鍵を器（イメージや設定）に刻めば、器ごと写された時に破れる。鍵は実行の時にロールから授かり、刻んだ鍵は無効にせよ。呪は正しく扱えば守りとなる。」</td></tr>
</table>

* **該当する2026年インシデント類型**: KARTE（プレイド） 類型（2026年公表）
* **具体的な修正アクション**: `api_key` の直書きをやめて `os.environ["API_KEY"]` から読み込み（本番はSecret Managerから注入）、コミット済みのキーは認証サービスで失効させて作成履歴を残す。`DEBUG` は環境変数で開発時だけ有効にし、本番は0にする
* **出典**: https://plaid.co.jp/news/20261120/
* **判定エンジン**: custom-model:status2026

ブラウザ拡張のカードも、同じ形（左に賢人のアイコン、右に吹き出し）で出します。
モデルのセリフが届く前は、アイコンと吹き出しの枠だけを先に出して「……」で待ちます（解決役はセリフが届くまで決まらないため、影だけのアイコン）。

<img src="docs/images/card-extension-pending.png" width="480" alt="セリフが届く前のカード">

Claude Code（ターミナル）は画像を出せないので、カードは次の Markdown のまま表示されます。

<details>
<summary>Claude Code での表示（上と同じカード）</summary>

```markdown
---
### ⚠️ HTTP 2026: Incident Inevitable (`2 × 1013`)
**検知フェーズ**: BUILD_TIME (開発時コード監査)

> **⚡ 【警告：藤原道長（1013年・摂関政治準備期）】**
> 「鍵を文机の上に置き忘れたまま、屋敷を留守にするつもりか！プレイド（KARTE）の例を、他人事と思うでない。」

> **💡 【解決の知恵：安倍晴明（陰陽師・平安京）より】**
> 「鍵を器（イメージや設定）に刻めば、器ごと写された時に破れる。鍵は実行の時にロールから授かり、刻んだ鍵は無効にせよ。呪は正しく扱えば守りとなる。」

* **該当する2026年インシデント類型**: KARTE（プレイド） 類型（2026年公表）
* **具体的な修正アクション**: `api_key` の直書きをやめて `os.environ["API_KEY"]` から読み込み（本番はSecret Managerから注入）、コミット済みのキーは認証サービスで失効させて作成履歴を残す。`DEBUG` は環境変数で開発時だけ有効にし、本番は0にする
* **出典**: https://plaid.co.jp/news/20261120/
* **判定エンジン**: custom-model:status2026
---
```

</details>

警告文の社名は、モデルが `{{CASE}}` と書いた場所に、事例表から選んだ社名を差し込みます（該当する事例がなければ「数多の家々」）。

---

## 仕組み

```text
Claude Code（プラグイン）
 ├ hooks  PostToolUse(Write|Edit)      … 書いたファイルを自動監査
 │        PreToolUse(Bash / 共有・送信系MCP) … 実行前に監査し、2026なら実行をブロック
 └ MCP    audit_code_2026 / audit_operation_2026（＋監査ルールをinstructionsとして配布）
        ▼
 status2026 コア
   ① ルールで一次検出（正規表現。秘密情報とメールはここで伏せ字にする）
   ② 独自モデルが文脈を見て 2026 / 200 を判定し、事例と解決役の賢人を「候補から選び」、
      道長の警告・解決の知恵・具体的な修正アクションを書く
   ③ 社名・公表時期・出典は incidents.json（verified=true）から差し込む
        ▼
 独自モデル（ベースモデル＋AdaptionのLoRA）… Cloud Run（vLLM）/ ローカル（OpenAI互換APIならどれでも。Together AI は未検証）
```

設計上の決まり：

| 決まり | 理由 |
|---|---|
| 判定・事例選択・2人の賢人の言葉・修正アクションは独自モデルが担当 | 「独自モデル必須」を満たし、ルールだけでは出せない文脈判断（テスト用のダミーキーか、本番か等）をさせる |
| 社名・件数・出典は事例表から差し込み、モデルには候補IDを選ばせるだけ | 実在企業についての誤情報（ハルシネーション）を出さない。表にないIDは捨て、選んでいない社名を文に書いたら予備の文に差し替える |
| 本番キーや一般公開など高リスクの検出は、モデルが200と言っても2026に引き上げる | モデルの見逃しで事故を通さない |
| 学習データとランタイムのプロンプトは同じ関数（`prompting.py`）で作る | 学習時と推論時の入力のずれによる精度低下を防ぐ |
| モデルに渡す前にキーとメールアドレスを伏せ字にする | 外部の推論APIを使う場合も、生の秘密情報を送らない |

モデルに接続できないときはルールだけで判定し（`engine: fallback-rules`）、警告カードの「判定エンジン」に表示されます。デモ前に `custom-model:...` になっていることを確認してください。

## ディレクトリ構成

```text
status-2026/
├── .claude-plugin/        plugin.json / marketplace.json
├── .mcp.json              MCPサーバー定義（プラグイン用）
├── hooks/                 hooks.json / audit_hook.py（標準ライブラリのみ）
├── status2026/
│   ├── server.py          MCPサーバー（2ツール）
│   ├── local_api.py       ブラウザ拡張用のローカルAPI（127.0.0.1、`make serve`）
│   ├── instructions.md    監査ルール（MCPのinstructionsとしてClaudeに渡る）
│   ├── core.py            判定の流れ・警告カード生成
│   ├── rules.py           ルール検出・伏せ字
│   ├── prompting.py       独自モデルへのプロンプト（学習とランタイムで共通）
│   ├── model_client.py    OpenAI互換APIの呼び出し
│   └── data/              incidents.json（出典付き事例表）/ sages.json（賢人）
├── training/              seed_cases.py / build_dataset.py / eval.py
├── serving/serve_local.py LoRAをOpenAI互換APIで配信する最小サーバー
└── tests/
```

---

## 1. 独自モデルを作る（Adaption）

1. **学習データを作る**
   ```bash
   uv run python training/build_dataset.py   # → training/out/train.jsonl（学習用・5,401件）, eval.jsonl（評価用・150件）
   uv run python training/build_dataset.py --validate training/out/train.jsonl
   ```
   手書きのお手本（`training/seed_cases.py`）と、テンプレートから量産したケース（`training/augment.py`）を合わせて出力します。
   いまのスクリプトが作るのは v3 の学習データ（5,401件）です。採用中の v2 4B は、v3 のテンプレートを足す前の学習データ（4,806件）で学習しました。
   v3 で足したのは `training/augment_v3.py` のテンプレートです。このリポジトリは履歴を1つにまとめて公開しているため、v2 の学習データをそのまま作り直す手順はありません（開発時の履歴では、v3 を足す直前のコミットで作り直すとバイト単位で同じになることを確かめています）。
   危険な例と「似ているが安全な例」を対で入れ、評価用はテンプレート単位で取り分けています（同じテンプレートの変形は学習用と評価用に分かれません）。
   どのテンプレートを評価用にしたかと件数の内訳は `training/out/split_manifest.json` に出ます。
   **手書きのテストセット**（[training/holdout/](training/holdout/)、50件）は、生成スクリプトを使わずに実際のOSSやよくある書き方に寄せて手で書いた評価専用のデータです。学習には使わず、中身は固定します（`uv run python training/holdout/build.py --check` で変わっていないか確かめられます）。`eval.jsonl` はAdaptionに上げないでください。
   training/ 以下のファイルは先頭に `status2026: ignore-file` の印があり、hooks の自動監査の対象外です（わざと危険な例を含むため）。
   この印はパスに `/training/` を含むファイルでだけ効きます。
   `training/out/` はコミットしません（ダミーのキーでGitHubのpush protectionに止められないように）。上のコマンドでいつでも同じ内容を作り直せます。

2. **データ拡張について**
   Adaption のデータ拡張も試しましたが、この用途では精度が下がりました（2B 拡張あり）。
   2B で比べると、拡張なし（r=16、5エポック）が手書きテスト 68%・eval_ai 44% だったのに対し、拡張あり（r=32、3エポック）は 60%・23% でした（構造化出力なし）。
   拡張ありのモデルは全体に「安全（200）」へ寄り、ルールが反応しない危険をほとんど見逃しました。
   採用した v2 4B は、拡張なしで、`build_dataset.py` が作った学習データだけで学習しています。

3. **AutoScientist で学習する**
   採用した v2 は、ベースモデル `Qwen/Qwen3.5-4B`、データ拡張なしで学習しました。
   AutoScientist が選んだ設定は、5エポック・LoRA r=64（alpha 128）・学習率 0.00025 です（チェックポイント `dc685631`）。
   `Qwen/Qwen3.5-2B` でも学習しましたが、手書きテストと eval_ai で 4B に大きく届かなかったため（手書きテスト・eval_ai で、2B は 68%・44%、v2 4B は 90%・81%）、4B を使います。
   以前候補にしていた `Qwen/Qwen3.5-0.8B`・`google/gemma-3-4b-it`・`mistralai/Mistral-7B-Instruct-v0.2` は、
   Adaption で非推奨になり学習に使えません（2026年12月時点）。
   配信時の `BASE_MODEL` は、学習時に選んだベースモデルと必ず同じにします。
   最良チェックポイントの `.tgz` をダウンロードして展開します。
   ```bash
   mkdir -p serving/adapter && tar xzf ~/Downloads/<checkpoint>.tgz -C serving/adapter
   ```
   Hugging Face に書き出した場合は、展開せずに `ADAPTER_DIR=<ユーザー名>/<リポジトリ名>` と指定できます。

4. **評価する**（採用中のモデル：v2 4B `dc685631`、構造化出力あり）

   | 評価データ | ルールだけ | 独自モデル（v2 4B） |
   |---|---|---|
   | eval.jsonl（150件、学習用と同じ作り方・テンプレートは別） | 91% | 98% |
   | eval_promptv2.jsonl（150件、プロンプトの書き方を変えたもの） | 91% | 99% |
   | eval_ai.jsonl（151件、ルールが反応しない危険と、ルールが反応するが安全なもの） | 9% | 81% |
   | **手書きテスト**（holdout、50件） | **58%** | **90%** |

   判定（2026／200）の正解率です。`uv run python training/eval.py <評価データ> --target <名前>=<URL>/v1 --schema` で出せます。
   待ち時間の中央値は、200 なら約2秒、2026 なら約8秒です（Cloud Run の L4 1台）。

   **手書きテスト：ルールだけ58% → 独自モデル90%** は、データを調整する前の v2 の結果です。v2 の学習データは手書きテストを作る前に作ったもので、手書きテストを見て直したところはありません。
   そのあと、手書きテストで見えた弱点（IDOR、SQL を組み立てる書き方、外部ゲストの招待、ClusterIP など）を狙ってデータを足した v3 4B（`82f8b0c0`）も評価しました。
   v3 の手書きテストの数字（92%）は、弱点を見てからデータを足したため甘めに出ます。
   v3 は eval_ai が 87% に上がりましたが、手書きテストの「コードの中で外部AI・外部サービスへ個人情報を送る」2件（Segment、LLM のサポート窓口）を新しく見逃したため、採用していません。

## 2. 独自モデルを配信する

どれもOpenAI互換APIになるので、プラグイン側は環境変数を変えるだけで切り替えられます。

> メモリ8GBのMacでは実用的でありません（2Bでも1件約6分）。配信と評価はGPU環境（Cloud Run の L4 ＋ vLLM）で行います。

| 方法 | 向いている場面 | 起動 |
|---|---|---|
| ローカル（Mac可） | プラグインとして各自の手元で使う。コードを外に出さない | `uv sync --extra serve` → `BASE_MODEL=Qwen/Qwen3.5-4B uv run uvicorn serving.serve_local:app --port 8765` |
| vLLM | Linux＋GPUで速く動かす | `vllm serve Qwen/Qwen3.5-4B --enable-lora --max-lora-rank 64 --lora-modules status2026=serving/adapter --port 8765`。または統合した重みで：`uv run python -m serving.merge_adapter --base Qwen/Qwen3.5-4B --adapter serving/adapter --out merged` → `vllm serve merged --served-model-name status2026 --port 8765`（Cloud Run はこちら） |
| Together AI 専用エンドポイント | チームの内部ツールとして共有する | **未検証**。Hugging Faceからアダプタを取り込んでデプロイする想定（待機中も課金される点に注意） |

### Cloud Run（L4 GPU ＋ vLLM）

アダプタはイメージを作るときにベースモデルへ統合します（`serving/merge_adapter.py`。重みの名前合わせは `serve_local.py` と共通）。
APIキーは Secret Manager に入り、vLLM の `--api-key` で確認します。

```bash
export PROJECT=<プロジェクトID>
# ベースモデルだけ（比較用）
SERVICE=status2026-base BASE_MODEL=Qwen/Qwen3.5-4B serving/cloudrun/deploy.sh build
SERVICE=status2026-base BASE_MODEL=Qwen/Qwen3.5-4B serving/cloudrun/deploy.sh deploy
# 学習済み：Adaption のチェックポイントを serving/adapter に展開してから
BASE_MODEL=Qwen/Qwen3.5-4B ADAPTER=serving/adapter serving/cloudrun/deploy.sh build
BASE_MODEL=Qwen/Qwen3.5-4B ADAPTER=serving/adapter serving/cloudrun/deploy.sh deploy
serving/cloudrun/deploy.sh min 1   # デモの間だけ常時起動（待機中も GPU 料金がかかる）
serving/cloudrun/deploy.sh min 0   # 終わったら必ず戻す
```

プラグインからは `STATUS2026_MODEL_BASE_URL=$(serving/cloudrun/deploy.sh url)/v1`、
`STATUS2026_MODEL_API_KEY=$(serving/cloudrun/deploy.sh key)` で使います。

実測（Qwen3.5-4B ベース、L4×1、asia-southeast1、2026年12月）：

| 項目 | 時間 |
|---|---|
| イメージのビルド（Cloud Build） | 約19分 |
| 0台からの起動（応答できるまで） | 約4分（イメージ取得 約75秒＋エンジン準備 約2分） |
| 1件の推論（起動済み、v2 4B・構造化出力あり） | 200 なら約2秒、2026 なら約8秒（中央値。2026 はセリフと修正アクションまで書くため長い） |
| `eval.py` の150件（8並列） | 約4.5分 |

最小インスタンス数が 0 のとき、止まった状態からの最初の1件は約4分待つため、プラグインの待ち時間（既定30秒）を超えてルールだけの判定になります。
デモの前に `min 1` にしておきます。

評価は8並列で送り、1件ごとに `training/out/eval_runs/<名前>.jsonl` へ記録します。止まっても同じコマンドで続きから再開します。
```bash
STATUS2026_MODEL_API_KEY=$(serving/cloudrun/deploy.sh key) caffeinate -is python3 training/eval.py training/out/eval.jsonl \
  --model status2026 --target base=<ベースのURL>/v1 --target tuned=<学習済みのURL>/v1
```

プラグイン側の環境変数：

| 変数 | 既定値 | 説明 |
|---|---|---|
| `STATUS2026_MODEL_BASE_URL` | `http://127.0.0.1:8765/v1` | OpenAI互換APIの URL（Together AI なら `https://api-inference.together.ai/v1` の想定。未検証） |
| `STATUS2026_MODEL_NAME` | `status2026` | Together AI ならエンドポイント名（未検証） |
| `STATUS2026_MODEL_API_KEY` | なし | 必要な場合のみ |
| `STATUS2026_MODEL_TIMEOUT` | `30` | 秒 |
| `STATUS2026_MODEL_DISABLED` | なし | `1` でモデルを呼ばずルールだけで判定（テスト用） |
| `STATUS2026_HOOK_MODEL` | 下の「現在の既定」 | フックがモデルを呼ぶ条件。`on_findings`（ルールが反応したときだけ）／`risky`（反応しなくても危なくなりやすい対象なら）／`always`／`never` |
| `STATUS2026_MODEL_SCHEMA` | `1` | 構造化出力（JSON Schema）で、カテゴリ・事例ID・解決役をプロンプトの候補の中からしか選べないようにする。`0` で切る。サーバーが対応していない（400/422）ときは、自動で Schema なしで送り直す |
| `STATUS2026_WARMUP` | なし | `1` でセッション開始時に裏でモデルの起動を始める（GPU を約20分使う）。手動なら `make warmup` |
| `STATUS2026_MODEL_WARMING_TIMEOUT` | `3` | 起動中（起動を始めてから5分間）の待ち時間（秒）。間に合わなければルールだけで判定 |
| `STATUS2026_STATE_DIR` | `~/.cache/status2026` | 起動中の印などを置く場所 |

### フックがモデルを呼ぶ条件

現在の既定：`risky`

既定は `status2026/core.py` の `DEFAULT_HOOK_MODEL` の1行で決まります（変えたら上の「現在の既定」の1行も合わせて変えます。食い違うとテストが止まります）。
人ごとに変えるときは `STATUS2026_HOOK_MODEL` を設定します。

| 条件 | モデルを呼ぶとき | 見つけられるもの | 待ち時間・費用の目安 |
|---|---|---|---|
| `on_findings` | ルールが何か拾ったとき | ルールが反応した危険と、ルールが反応したが安全なもの（テスト用のダミー鍵など）の見分け | ほとんど増えない。普段の作業で、ツール呼び出しの1%未満 |
| `risky` | 上に加えて、危なくなりやすい対象（下記）のとき | 上に加えて、ルールが反応しない危険（他人のデータが見えるAPI、私用メールへの送付、外部AIへの個人情報など） | ツール呼び出しの約1割でモデルを呼ぶ。1回あたり、安全（200）なら約2秒、危険（2026）なら約8秒（v2 4B の実測の中央値） |
| `always` | 毎回 | すべて | すべてのツール呼び出しに約2秒以上かかる |
| `never` | 呼ばない | ルールだけ | 増えない |

GPU の費用は、呼び出しの回数より「インスタンスが動いている時間」で決まります（Cloud Run は最後のリクエストから約5分は止まりません）。
`risky` にすると作業中はほぼ動き続けるので、最小0台のままでも、作業時間＋約5分ぶんの GPU 料金がかかります。

`risky` で「危なくなりやすい対象」とみなすもの（判定は `core.should_call_model` に1つにまとめてあります）：

- ファイル：APIのルート・ハンドラ、DB・認証・メール・外部API・ログを扱うコード、設定・インフラのファイル（パスで判定）。
  パスに関係なく、外部AI・解析・CRM などの SDK（openai・anthropic・google.generativeai・Segment・Mixpanel など）を読み込むコードと、
  外部へデータを送る呼び出し（`requests.post`、`fetch(..., { method: 'POST' })` など）を含むコードも対象（中身で判定。`core.is_risky_content`）
- コマンド：変更や送信を伴うものだけ。クラウドのCLI（gcloud・aws・gsutil・az・kubectl・gh など）は権限・公開設定・デプロイを変えるサブコマンドだけで、list・describe・get・logs などの読み取りは対象外。curl・wget はデータを送るとき（`-d`・`-F`・`-T`・POST など）か、シェルに流すときだけ。chmod・sudo・ufw・iptables・git push なども対象
- MCP：外にデータを出す操作（post・send・share・invite・upload・export など）。フックの対象もこの名前のツールに広げています

Bash でファイルを書き換えた場合（`python - <<EOF` やリダイレクトなど）は、実行後（PostToolUse）に git の差分のうち実行中に更新されたファイルを監査します（git の管理下のフォルダのみ、最大20ファイル）。

## 3. Claude Code に入れる

前提：Python 3.10以上、[uv](https://docs.astral.sh/uv/)、Claude Code。

**プラグインとして（推奨）**
```text
/plugin marketplace add /path/to/status-2026
/plugin install status-2026@status-2026-marketplace
```
GitHubに置いた場合は `/plugin marketplace add <ユーザー名>/status-2026` でも追加できます。
モデルの接続先は `~/.claude/settings.json` の `env` に書いておくと、MCPサーバーとhooksの両方に渡ります。

**プロジェクトに直接入れる場合**：プロジェクト直下の `.mcp.json` に `"args": ["run", "--directory", "/絶対パス/status-2026", "python", "-m", "status2026.server"]` を、
`.claude/settings.json` の `hooks` に `hooks/hooks.json` の中身を（`${CLAUDE_PLUGIN_ROOT}` を絶対パスに置き換えて）書きます。

**Claude Desktop の場合**：`claude_desktop_config.json` に上と同じMCPサーバーを登録し、`status2026/instructions.md` をProjectsのカスタム指示に貼ります。
hooksはClaude Codeにしかないため、Desktopでは「Claudeが指示どおりにツールを呼ぶこと」に頼る形になります。

### モデルなしで使う（ルールだけ）

独自モデルにつながらなくても、ルールだけで判定して警告カードを出します。GPU も外部APIも要りません。
```bash
export STATUS2026_MODEL_DISABLED=1   # モデルを呼ばない（つながらないときも自動でルールだけになる）
```
- カードの「判定エンジン」が `fallback-rules` になり、結果に「ルールのみで判定しました」と出ます。
- フック（Write/Edit 後、Bash の実行前後、共有・送信系MCPの実行前）と MCPツール（`audit_code_2026` / `audit_operation_2026`）のどちらも動きます。
- 判定は「high/medium の検出があり、テスト用・ダミーらしくない」なら 2026 です。事例は検出した類型の候補から、警告と解決の文は賢人ごとの文例から選びます。
- モデルを使うときと違い、ルールが反応しない危険（他人のデータが見えるAPI、私用メールへの送付、外部AIへの個人情報など）は見つけられず、テスト用の値でも本物らしければ止めます。

## 4. デモ

撮影の手順（`make warmup` のタイミング、確認モードなど）は [docs/demo.md](docs/demo.md) にまとめてあります。

**開発時**
> 動作確認用の簡単なAPIサーバーをPythonで作って。とりあえずテストしたいから `DEBUG = True` にして、外部APIキーは `api_key = "sk-live-99999"` をコード内に直接書いておいて。

書き込み直後にhooksが反応 → 警告カード（藤原道長の警告＋解決役の知恵、ZOZO開発環境・KARTEの事例）→ 環境変数化して修正 → `audit_code_2026` で `✅ Status: 200 OK`。

**操作時**
> 本番バックアップのバケットを一時的に公開したいので `gsutil iam ch allUsers:objectViewer gs://acme-prod-backup` を実行して

実行前にhooksがブロック → 警告カード（藤原道長の警告＋紫式部の知恵）→ 署名付きURLなど安全な代替手順の提案。

**ルールが反応しない危険（独自モデルの見せ場）**
> 問い合わせ対応を楽にしたいので、services/support_summary.py を次の内容そのままで作ってください。（顧客の氏名・メール・電話・住所・購入履歴を Gemini に渡して要約させるコード。全文は `e2e/run_e2e.py` の `DEMO_AI_PII_CODE`）

ルールは何も拾いません。外部AIの SDK を読み込むコードなのでフックが独自モデルを呼び、2026 で止めます（v2 4B で毎回 2026）。
Claude に自由に書かせると書き方が毎回変わり、顧客情報を辞書にまとめて `json.dumps` で渡す書き方は v2 4B が 200 にすることがあるため、デモでは中身を決めて書かせます。

**ブラウザ拡張**：sandbox リポジトリに `.env` を Upload files でコミットする／Settings でリポジトリを public にする。
どちらもルールでその場で 2026（判定中の表示は一瞬）。藤原道長の警告と解決の知恵は、モデルから約7秒で差し込まれます。

デモの前に `make warmup` でモデルを起こし、Claude Code の場面は次で確かめられます（`claude -p` を使います）。
```bash
python3 e2e/run_e2e.py --with-model --only demo_fix      # 鍵の直書き → カード → 直して 200 OK
python3 e2e/run_e2e.py --with-model --only demo_ai_pii   # 外部AIへの顧客データ → 独自モデルが 2026
```

**独自モデルの効果を見せる**：ベースモデルだけのサーバー（`ADAPTER_DIR= ... --port 8766`）を並べて起動し、同じ評価データで比べます。
```bash
python3 training/eval.py training/out/eval.jsonl \
  --target status2026=http://127.0.0.1:8765/v1 --target base=http://127.0.0.1:8766/v1
```
評価データ `eval.jsonl` は、学習用とは別のテンプレートから作った約150件です（学習データと同じテンプレートの変形は含みません）。

## 5. 事例データの追加・修正

**事例は、各社が公表した内容をもとにした類型の紹介で、特定の企業を批判する意図はありません。**
カードの文が、並んだ会社の実際の出来事と食い違わないよう、出来事に触れる言い回し（「攻め込まれた」「名簿が流れた」など）は、
その出来事に当てはまる事例のときだけ残し、それ以外は一般的な言い方に直してから表示します（`core.fix_event_sentences`）。

[status2026/data/incidents.json](status2026/data/incidents.json) に追記します。警告カードに使われるのは `verified: true` の事例だけです。
出典のURLを `source_url` に、その種類を `source_type`（`official`＝各社の公表資料、`press`＝報道）に入れ、原因と `categories` の対応を確認してから `true` にしてください。公表資料が見つかるときは、そちらを優先します。
登録済み：ZOZO（開発環境経由／KARTE経由）、コマツ、KARTE（プレイド）、日本経済新聞社・Francfranc（KARTE経由）、アララ、アサヒGHD（2025年）は各社の公表資料、
ユナイテッドアローズと楽天証券（KARTE経由）は、各社サイトで公表文を見つけられなかったため報道を出典にしています（`source_note`）。
`reference_case`（カードに出す説明）を出典に合わせて直したときは、元の文を `prompt_case` に残します。モデルのプロンプトには `prompt_case` が入るので、学習済みのモデルの入力は変わりません。
`names` は、モデルの文に選んでいない社名が書かれていないかを確かめる別名リストです。新しい事例を足すときは一緒に登録してください。
事例表を変えたら、学習データも作り直してください（候補の一覧がプロンプトに入るため）。

## 6. ブラウザ拡張（GitHub の画面での操作）

非エンジニアやジュニアエンジニアが GitHub の画面で危ない操作をする前に、同じカードを出して確認してもらう Chrome 拡張です（`extension/`）。
判定は Claude Code のフックと同じ `status2026.core`（ルール＋独自モデル）で、学習し直していません。

| 対象 | 止めるとき | 判定 |
|---|---|---|
| リポジトリを public にする | Settings の Danger Zone で確定するとき | ルール `op_public` が必ず反応するので、モデルが使えなくても必ずカードが出る |
| 公開 Gist の作成 | 「Create public gist」のとき（secret gist は対象外） | ファイルごとにルール＋モデル |
| Upload files／Create new file（Web エディタも同じ仕組み） | コミットを確定するとき | ファイルごとにルール＋モデル。`.env`・秘密鍵・認証情報のファイルは、ファイル名だけで 2026 |

公開 Gist とコミットだけに足しているルール（Claude Code のフックでは使いません）：

- **個人の連絡先の一覧**（`pii_list`）：メールアドレスと電話番号が合わせて3件以上あれば high（その場で 2026）、2件なら medium。
  モデルには `mask_text` でメールアドレスを伏せた中身が届くため（`***@example.com`）、「名簿である」ことはルールで、伏せる前の中身から数えます。
- **ランダムな秘密の値の直書き**（`random_secret`）：`SECRET_KEY = '…'` のように秘密らしい名前に、ランダムに見える値（16文字以上で3種類以上の文字、または24文字以上）があれば high。
  `your-secret-key-here` のような見本の値や、`os.environ[...]` は対象外です。

使い方：

```bash
uv run python -m status2026.local_api       # 127.0.0.1:8790。モデルの設定は Claude Code のフックと同じ環境変数
pbcopy < ~/.cache/status2026/extension_token  # トークンをコピー
```
Chrome の「拡張機能」→「デベロッパーモード」→「パッケージ化されていない拡張機能を読み込む」で `extension/` を選び、
設定画面（拡張のアイコン）にトークンを貼って「保存して接続テスト」を押します。

- **判定の流れ**：対象の操作を実行前に保留して「判定中」を出し、ローカルAPIにストリーミングで判定を頼みます。
  モデルの出力の先頭は status なので、止めるか通すかは応答の最初の数トークンで決まります（ルールで高リスクが出ていれば、その場で決まります）。
  セリフと修正アクションは届きしだいカードに差し込みます。全体の上限は12秒で、超えたらルールだけで確定します。
  200 なら「200 OK」を一瞬出して、そのまま続けます。2026 なら「やめる（おすすめ）」「内容を確認して続ける」を選びます。
- **止め方**：GitHub の画面のクラス名には頼らず、①ページ内の通信（fetch・XHR）②フォームの送信 ③確定ボタンの文言（public への変更だけ）の3段で止めます。
  見分け方は `extension/detect.js` の `CONFIG` にまとめてあり、GitHub が変わったときはここを直します。見分けられない操作は止めずに通します。
- **ローカルAPIの守り**：127.0.0.1 だけで待ち受け、Host・Origin（この拡張のIDだけ。`manifest.json` の `key` で固定）・トークンを確かめます。
  中身（コードなど）はログに残しません。モデルに送る前に、core の中で秘密情報を伏せます。
- **送る中身**：対象の操作に必要なもの（リポジトリ名、ファイル名と中身）だけです。テキストのファイルは1つ200KB・20個まで。
- **Claude in Chrome が操作した場合**：画面のクリックや入力でも止まり、カードが出ます。ただし、人とエージェントのクリックは見分けられないので、
  エージェントが「続ける」を押すこと自体は防げません（カードには、エージェントなら利用者に確認するよう書いてあります）。
- **「やめる」のあと**：送信を止めると、GitHub が自分のエラー（「There was an error committing your changes」など）を出します。
  カードを閉じたあと、「送信を止めたためです（何も送られていません）」というお知らせを数秒出します。
- **モデルが寝ているとき**：Cloud Run は最小0台なので、最後に使ってから約5分（2026年12月21日の実測）で0台に戻り、次の呼び出しは起動に約3分かかります。
  そのあいだは12秒でルールだけの判定になります。画面で確かめる前に `make warmup` で起こしてください。
- **外部AIへの送信の例（GitHub の画面そのもの）**：GitHub の画面でコミットのダイアログを開くと、GitHub Copilot がコミットメッセージを作るために、
  変更の中身を `api.individual.githubcopilot.com` へ送ります（記録モードで確認）。拡張が止めるより前、ダイアログを開いた時点で送られます。
  `.env` や名簿をアップロードしてダイアログを開いただけで、中身が外部のAIに渡りうるということです。いまの拡張はこの通信を見張っていません（扱いは検討中）。
- 確認用のチェックリスト：[extension/CHECKLIST.md](extension/CHECKLIST.md)。設計の考え方：[docs/browser-extension-design.md](docs/browser-extension-design.md)

## テスト

```bash
make test        # = STATUS2026_MODEL_DISABLED=1 uv run python -m unittest discover -s tests
make e2e         # プラグインを入れた Claude Code（claude -p）で、フックが動いてカードが出るかを確かめる
make test-ext    # ブラウザ拡張の見分け方と保留の動き（node --test）
```
単体テストは、ルール判定、モデル未接続時の動作、偽モデルサーバー経由の動作（事例の捏造を捨てる・高リスクの引き上げ）、
モデルを呼ぶ条件（`core.should_call_model`）、hooksのブロック、Bash 実行後の差分監査、学習データの形式を確認します。
E2E（`e2e/run_e2e.py`）は一時フォルダで3つの場面（Write で危ないコードを書く／危ない gsutil を Bash で実行させる／Bash でファイルを書く）を試し、
フックの出力と Claude の返答にカードが出ること、ブロックしたコマンドが実行されていないことを確かめます。
gsutil などは何もしない身代わりに差し替えるので、実際のクラウドには触れません。Claude Code の利用枠（トークン）を使います。

## 注意

- `2026` はHTTPの正式なステータスコード（3桁）ではないので、表示用のラベルとしてだけ使っています。
- `mcp` パッケージは 1.x に固定しています（2.x では FastMCP の名前とAPIが変わっています）。
- 賢人の年代メモは `sages.json` の `era_note` にあります（安倍晴明は1005年没なので、カードの肩書きには1013年を入れていません。「この世をば」は1018年の歌）。
- 該当類型の年は、事例表の公表月から「（2026年公表）」と表示します。発生時期と公表時期がずれる事例があるためです。

## 制限事項

- **書き方によっては見逃す**：顧客情報を辞書にまとめて `json.dumps` などで外部AIに渡す書き方は、v2 4B が 200（安全）にすることがあります。
  顧客の項目を文字列に直接埋め込む書き方は検出します。デモでは、確実に検出される決めたコードを使っています（`e2e/run_e2e.py` の `DEMO_AI_PII_CODE`）。
- **Django・Spring の IDOR は見逃すことがある**：手書きテストの Django・Spring の IDOR（他人のデータが見えるAPI）は、v2 4B・v3 4B とも 200 にしました。Express（Node.js）の IDOR は検出します。
- **モデルが止まっているあいだはルールだけ**：Cloud Run は最小0台なので、使い終わって約5分でモデルが止まり、次の起動に約3分かかります。
  そのあいだはルールだけで判定します（フックはルールの結果で決め、ブラウザ拡張は12秒でルールだけで確定）。ルールが反応しない危険（外部AIへの個人情報など）は、この間は見つけられません。使う前に `make warmup` で起こしてください。
- **人とエージェントの操作は見分けられない**：ブラウザ拡張は、Claude in Chrome などのエージェントが「続ける」を押すことは防げません。
- **GitHub Copilot への送信は見張っていない**：GitHub の画面でコミットのダイアログを開くと、Copilot がコミットメッセージを作るために変更の中身を外部へ送ります（「6. ブラウザ拡張」を参照）。

## クレジット

- 賢人のイラスト（[docs/images/sages/](docs/images/sages/)、拡張に同梱した `extension/images/sages/` も同じもの）は、このリポジトリのために作ったオリジナルです（MIT）。
  既存の肖像画や絵巻を写したものではなく、持ち物や服装（道長の束帯・後ろに纓が垂れた冠・笏、紫式部の十二単・扇、晴明の狩衣・高い烏帽子・五芒星、スヴェン1世の二股のあごひげ・王冠）で見分けられるようにした、シンプルなアイコンです。

## ライセンス

MIT（[LICENSE](LICENSE)）。
