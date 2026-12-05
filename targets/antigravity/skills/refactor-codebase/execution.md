## Antigravity での実行

広く機械的な編集や長い確認は Root と同じ推論レベルの Gemini 4 Hydrogen に任せる。Root のモデル・推論レベルを確認できない場合は委任を開始しない。標準 Orchestrator の handoff 判定と `run_hydrogen.py` の成否判定（`denied_actions` や権限拒否・空応答時は未完了扱い）は [Hydrogen への委任条件](references/hydrogen.md) に従う。スクリプトはこのスキルのディレクトリを基準に実行する。

```bash
python3 -I -S -B scripts/workflow.py start --product antigravity [--cd <dir>] [--steps 1,3] <slug>
python3 -I -S -B scripts/workflow.py resume <実行フォルダ>
```

1. 開始前の探索を Root が行い、`exploration.md` に記録する。既存チェックを実行して基準 JSON を作り、`baseline` で記録する（長い確認は `delegate-verification` を使える）。

   ```bash
   python3 -I -S -B scripts/workflow.py baseline <実行フォルダ> <変更前の確認.json>
   ```

2. 工程ごとに `begin` で開始時の SHA を記録する。一工程につき一つのレビュー可能な candidate とコミットを計画し、広く機械的な変更（多数の呼び出し元の置き換え、ファイルをまたぐ抽出、宣言の大量移動など）を Hydrogen に委任する場合、標準 Orchestrator を使わないときは工程ごとの依頼を `step-<番号>.prompt.md` に書いて `scripts/run_hydrogen.py` に `--role implement` を付けて実行する（小さく簡単な変更は Root が直接行い、工程 5 を委任した場合は移動以外の変更がないことを差分で確かめる）。

   ```bash
   python3 -I -S -B scripts/run_hydrogen.py run --role implement --root-model <選択中のRootモデル> --root-effort <Rootのeffort> --cd <対象リポジトリ> --prompt-file <実行フォルダ>/step-<番号>.prompt.md
   ```

3. Root が差分を読み、今回の変更だけをステージして `candidate` で記録する。変更後の確認結果 JSON は `{"tree": "<候補のツリーID>", "checks": {...}}` の形式で保存する。

4. 変更にレビュー対象が含まれる場合は `review-changes` スキルの手順で `--uncommitted --source-head <工程のstart_head> --candidate-tree <candidate.tree>` を指定して実行し、`/configure-reviews` の保存設定（未設定時は Neon）の担当全員の完了を確認する。candidate 全体を対象にし、`--path` で分割しない。

5. `ready` で検証結果とレビュー実行フォルダを照合し（Hydrogen に委任した工程のみ `--delegated` を付ける）、確認済みのパスだけを明示してコミットし、`resume` で記録を確定する。工程を保留する場合は作業ツリーを clean にして `defer` を使う。

   ```bash
   python3 -I -S -B scripts/workflow.py begin <実行フォルダ> <工程番号> [--check <キー>]
   python3 -I -S -B scripts/workflow.py candidate <実行フォルダ> [--path <変更したパス>]
   python3 -I -S -B scripts/workflow.py ready <実行フォルダ> <工程の確認.json> --review completed --review-record <レビュー実行フォルダ> [--delegated] --note "<採用根拠とレビュー結果>"
   git --literal-pathspecs commit --only -m "<工程名>: <変更内容>" -- <確認済みのパス>...
   python3 -I -S -B scripts/workflow.py resume <実行フォルダ>
   ```
