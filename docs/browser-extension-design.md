# Status 2026 ブラウザ拡張（GitHub 用）設計案

> 状態：12/17 に方針を決め、実装済み（`extension/`・`status2026/local_api.py`）。確認は `extension/CHECKLIST.md`

## ねらい
非エンジニアやジュニアエンジニアが GitHub の画面で危ない操作をする前に、Status 2026 のカードを出して一度立ち止まってもらう。
判定は Claude Code のフックと同じ `status2026.core`（ルール＋v2 4B）を使い、学習し直さない。

## 全体の形

```
GitHub のページ
  └ content script（拡張）……対象の操作を実行前に止める → 中身を集める
        │  chrome.runtime.sendMessage
  service worker（拡張）……ローカルAPIに送る。つながらなければ「判定できませんでした」のカード
        │  HTTP POST 127.0.0.1:<port>/v1/audit   （Bearer トークン）
  ローカルAPI（python -m status2026.local_api）……core.audit_operation / audit_code をそのまま呼ぶ
        │  （秘密情報は core の中で mask_text を通してからモデルへ）
  Cloud Run の v2 4B（使えなければルールだけ）
```

- 拡張は Manifest V3。権限は `https://github.com/*`・`https://gist.github.com/*` と `http://127.0.0.1/*` だけ。
- カードは Shadow DOM の中に描くので、GitHub の CSS の影響を受けない。ボタンは「やめる（おすすめ）」「内容を確認して続ける」の2つ。
  平安のセリフの下に、非エンジニア向けの説明を1行添える（例：「このリポジトリの中身が、世界中の誰でも見られるようになります」）。
  説明文はモデルに書かせず、ルールの検出とカテゴリごとの定型文から作る（学習し直さなくてよく、内容がぶれない）。
- 判定待ちの間は操作を保留し、カードに「判定中」と出す。モデルはストリーミングで受け取り、出力の先頭の status が届いた時点で止めるか通すかを決める（ルールで高リスクが出ていれば、その場で決まる）。
  セリフと修正アクションは届きしだい差し込む。全体の上限は12秒で、超えたらルールだけで確定する（v2 4B は 2026 の出力全体に約8秒かかるが、status は最初の数トークンで出る）。

## 対象と、既存の入力形式への置き換え

| 対象 | 止めるところ | core に渡す形 | 送る中身 |
|---|---|---|---|
| 1. リポジトリを public にする | Settings の Danger Zone の「Change visibility」で最後に確定するとき | `audit_operation(operation_type="permission_change", description="GitHub のリポジトリ <owner>/<repo> を public（誰でも見られる）にする", target="<owner>/<repo>")` | リポジトリ名と、private から public への変更であること。ルール `op_public` が high で反応するので、モデルが使えなくても必ずカードが出る |
| 2. 画面からのコミット（Upload files / Create new file / Web エディタ） | 「Commit changes」を確定するとき | ファイルごとに `core.prepare_file(path, content)`（`audit_code` に、ファイル名だけで危ないもの＝`.env`・`*.pem`・`id_rsa` などの検出 `sensitive_file` を足したもの） | テキストのファイルだけ（1ファイル 200KB・最大20ファイル。Claude Code の bash-post と同じ上限） |
| 3. 公開 Gist の作成 | 「Create public gist」を押したとき（secret gist は対象外） | ファイルごとに `core.prepare_file`（ルール＋モデル。公開なので、ルールが何も拾わなくてもモデルに見せる）。中身の個人情報はモデル頼み（ルールは操作の文の中しか見ない） | ファイル名と中身 |
| （余裕があれば）Collaborator の追加・Admin の付与 | 招待を確定するとき | `audit_operation(operation_type="permission_change", description="<相手> を <repo> に <role> 権限で招待")` | 相手のユーザー名・権限。今回直したルールで、招待は持ち出し扱いにならない |
| （余裕があれば）公開リポジトリのコメントへのトークン貼り付け | 「Comment」を押したとき（リポジトリが public のときだけ） | `audit_code(本文, "comment.md")` | コメント本文 |

- `audit_*` は今の形のまま使う。プロンプトの形は学習時と同じなので、v2 4B を学習し直さずに判定できる。
- 拡張からローカルAPIへは同じ PC の中で送るだけで、外には出ない。モデル（Cloud Run）に送る前に、core の中で `mask_text` が秘密情報とメールアドレスを伏せる（Claude Code のフックと同じ）。
  拡張の側でも、ローカルAPIに送る前に、送る項目を上の表の範囲に絞る（ページ全体の HTML は送らない）。

## GitHub の画面が変わっても壊れにくくする工夫
GitHub の HTML のクラス名はよく変わるので、そこには頼らない。3段で止める。

1. **通信で止める（いちばん壊れにくい）**：ページの中（MAIN world）で `fetch` と `XMLHttpRequest` を包み、対象の書き込み（visibility の変更・コミット・Gist の作成・招待）の送信を、カードの答えが出るまで保留する。
   画面の作りが変わっても、送り先のURLと送る中身の形は変わりにくい。拡張は `chrome.scripting.registerContentScripts({world: "MAIN"})` で入れるので、GitHub の CSP の影響を受けない。
2. **フォームの送信で止める**：画面の作りが古い（React でない）ページは、`document` の `submit` を capture 段階で受けて止める。ボタンの見た目には依存しない。
3. **ボタンで止める（最後の手段）**：上の2つで拾えない場合だけ、`button` の文言（英語・日本語）と `aria-label`・`data-testid` で見分ける。

- 見分け方（URLの形・送り先・フォームの項目名・文言）は `selectors.json` に分けて書き、コードと分ける。GitHub が変わったときは、ここだけを直す。
- 保存しておいた GitHub のページ（テスト用アカウントで取ったもの）に対して、見分け方が今も当たるかを確かめるテストを置く。週1回、CI で実際のページにも当てる。
- **見分けられなかったときは、止めずに通す**（GitHub の操作を壊さない）。代わりに、拡張のアイコンに「この画面は確認できていません」と出す。

## Claude in Chrome が操作した場合も止まるか

| Claude in Chrome の操作 | 止まるか |
|---|---|
| `computer`（画面のクリック・入力。ブラウザ内部の入力イベントとして届く） | **止まる**。人のクリックと同じイベントなので、capture の段階で止まり、カードが出る |
| `form_input`（値を入れる）のあとのクリック | **止まる**（同上） |
| `javascript_tool` で `button.click()` | **止まる**（click イベントが発生する） |
| `javascript_tool` で `form.submit()`・`fetch()` を直接呼ぶ | `form.submit()` は submit イベントを出さないので、2段目では止まらない。ただし1段目（`fetch`・`XHR` を包む）で止まる。包む前の `fetch` を別の iframe から持ってくるような、意図的な回避までは防げない |

- カードは、Claude in Chrome の画面写真や `read_page` にもそのまま映る。カードには「AI エージェントが操作している場合は、ここで止めて利用者に確認してください」と書く。
- **限界**：拡張からは、人のクリックと Claude in Chrome のクリックを確実には見分けられない（どちらも本物の入力イベントとして届く）。そのため、エージェントが「続ける」を押すこと自体は止められない。
  確実に止めたい場合は、Claude Code 側の PreToolUse フックで `mcp__claude-in-chrome__*` を見張る案がある。ただし `computer` の引数は座標なので、何を押そうとしているかまではわからない。今回は対象にしない。

## ローカルAPI
- `python -m status2026.local_api`（標準ライブラリの `http.server`）。`127.0.0.1` だけで待ち受ける。
- 起動するとトークンを作って `~/.cache/status2026/extension_token` に置く。拡張の設定画面に貼り付ける。トークンのないリクエストと、`Origin` が拡張でないリクエストは断る。`Host` が `127.0.0.1:<port>` でないものも断る（ほかのサイトからの DNS リバインディング対策）。
- 代わりに Chrome の Native Messaging を使うと、ポートを開けずに済む。ただし、インストールの手順が増える（JSON をOSごとの場所に置く）。12/19 までは HTTP で作り、Native Messaging はあとで検討する。
- モデルの設定（URL・キー・`STATUS2026_HOOK_MODEL` など）は Claude Code のフックと同じ環境変数を読む。モデルが使えないときは、core がルールだけで判定する（`engine: fallback-rules`）。

## 12/19 までの見積もり

| 作業 | 目安 |
|---|---:|
| ローカルAPI（トークン・Origin の確認・テスト） | 2〜3時間 |
| 拡張のひな形（MV3・service worker・設定画面・Shadow DOM のカード） | 3〜4時間 |
| 対象1：public への変更 | 2時間 |
| 対象3：公開 Gist | 2〜3時間 |
| 対象2：Upload files / Create new file | 3時間 |
| 対象2：Web エディタ（github.dev ではなく、github.com の編集画面） | 2〜4時間（通信の形しだい） |
| テスト用アカウントでの確認、Claude in Chrome での確認、README | 3時間 |
| 合計 | 約17〜22時間 |

- **12/19 に間に合う範囲**：対象1・3と、対象2のうち Upload files / Create new file。
- **間に合えば**：対象2の Web エディタ。
- **今回は見送り**：Collaborator・Admin の付与、コメントへのトークン貼り付け。
- 最初の半日で、実際の GitHub の通信の形（送り先・中身）を確かめる。ここで想定と違えば、見積もりを出し直す。
- 確かめるには、テスト用の GitHub アカウント（またはテスト用の private リポジトリ）が必要です。本物のリポジトリを public にする操作は、確認の際にも実際には行いません。通信を止めたところで終わりにします。

## 決めたこと（12/17）
1. ローカルAPIはトークン付きの HTTP。127.0.0.1 だけで待ち受け、この拡張の Origin（`manifest.json` の `key` で固定したID）からだけ受け付ける
2. 確認は private の `status2026-sandbox`（ダミーのみ）で行う。Gist は secret で作り、確認後に消す。public への変更と公開 Gist は、拡張の「確認モード」（最後は送信しない）で試す
3. 判定の上限は12秒（上のストリーミング）
4. 範囲：public への変更、公開 Gist、Upload files／Create new file。Web エディタは同じ仕組みで拾える見込み（要確認）。Collaborator・コメントは見送り
