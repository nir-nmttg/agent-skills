## Antigravity での実行

工程管理には専用 CLI `agent-skills workflow` を使う。

```bash
agent-skills workflow start [--cd <dir>] [--steps 1,3] <slug>
agent-skills workflow resume <実行フォルダ>
```

1. 開始前の探索を Root が行い、`exploration.md` に記録する。既存チェックを実行して基準 JSON を作り、`baseline` で記録する（長い確認は `delegate-verification` を使える）。

   ```bash
   agent-skills workflow baseline <実行フォルダ> <変更前の確認.json>
   ```

2. 工程ごとに `begin` で開始時の SHA を記録する。一工程につき一つのレビュー可能な candidate とコミットを計画し、広く機械的な変更（多数の呼び出し元の置き換え、ファイルをまたぐ抽出、宣言の大量移動など）は `delegate-implementation` に任せてよい（小さく簡単な変更は Root が直接行い、工程 5 を委任した場合は移動以外の変更がないことを差分で確かめる）。

3. Root が差分を読み、今回の変更だけをステージして `candidate` で記録する。変更後の確認結果 JSON は `{"tree": "<候補のツリーID>", "checks": {...}}` の形式で保存する。

4. 変更にレビュー対象が含まれる場合は `review-changes` スキルの手順で `--uncommitted --source-head <工程のstart_head> --candidate-tree <candidate.tree>` を指定して実行し、`/configure-reviews` の保存設定（未設定時は Carbon）の担当全員の完了を確認する。candidate 全体を対象にし、`--path` で分割しない。

5. `ready` で検証結果とレビュー実行フォルダを照合し（実装を委任した工程のみ `--delegated` を付ける）、確認済みのパスだけを明示してコミットし、`resume` で記録を確定する。工程を保留する場合は作業ツリーを clean にして `defer` を使う。

   ```bash
   agent-skills workflow begin <実行フォルダ> <工程番号> [--check <キー>]
   agent-skills workflow candidate <実行フォルダ> [--path <変更したパス>]
   agent-skills workflow ready <実行フォルダ> <工程の確認.json> --review completed --review-record <レビュー実行フォルダ> [--delegated] --note "<採用根拠とレビュー結果>"
   git --literal-pathspecs commit --only -m "<工程名>: <変更内容>" -- <確認済みのパス>...
   agent-skills workflow resume <実行フォルダ>
   ```
