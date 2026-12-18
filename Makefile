# よく使うコマンド
.PHONY: test test-ext e2e dataset holdout validate warmup serve

test: test-ext
	STATUS2026_MODEL_DISABLED=1 uv run python -m unittest discover -s tests

# ブラウザ拡張（extension/）の見分け方と保留の動き。node がなければ飛ばす
test-ext:
	@if command -v node >/dev/null; then node --test extension/test/*.test.js && node extension/test/toplayer.browser.js && node extension/test/visibility.browser.js && node extension/test/origin.browser.js; else echo "node がないので拡張のテストは飛ばします"; fi

# ブラウザ拡張用のローカルAPI（127.0.0.1:8790）
serve:
	uv run python -m status2026.local_api

# プラグインを入れた Claude Code（claude -p）で、フックが動いて警告カードが出るかを確かめる（ルールだけ。トークンを使う）
e2e:
	python3 e2e/run_e2e.py

dataset:
	uv run python training/build_dataset.py

holdout:
	uv run python training/holdout/build.py

validate:
	for f in train eval_promptv2 eval_ai; do uv run python training/build_dataset.py --validate training/out/$$f.jsonl || exit 1; done

# 独自モデル（Cloud Run）の起動を先回りして始め、応答まで待つ。GPU を約20分使う（最後のリクエストから約15分で0台に戻る）
warmup:
	python3 -m status2026.warmup
