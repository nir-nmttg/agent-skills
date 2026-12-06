## Codex での実行

工程管理には専用 CLI `agent-skills workflow` を使う。

```bash
agent-skills workflow start --product codex [--cd <dir>] [--steps 1,3] <slug>
agent-skills workflow resume <実行フォルダ>
```

1. 開始前の探索をメインの Codex が行い、`exploration.md` に記録する。既存チェックを実行して基準 JSON を作り、`baseline` で記録する（長い確認は `delegate-verification` を使える）。

   ```bash
   agent-skills workflow baseline <実行フォルダ> <変更前の確認.json>
   ```

2. 工程ごとに `begin` で開始時の SHA を記録する。機械的に分けられる編集は `delegate-implementation` に任せてよい（worktree を用意できない場合や編集範囲を保証できない場合は代替手順を使う）。

3. 変更したパスだけを `git add -- <変更したパス>` でステージし、`candidate` で候補を記録して影響範囲を確認する。確認結果 JSON は `{"tree": "<候補のツリーID>", "checks": {...}}` の形式で保存する。

4. 変更にレビュー対象が含まれる場合は `review-changes` を `--uncommitted --source-head <工程のstart_head> --candidate-tree <candidate.tree>` で実行し、`$configure-reviews` の保存設定（未設定時は Astra）の担当全員の完了を確認する。

5. `ready` で検証結果とレビュー実行フォルダを照合し、確認済みのパスだけを明示してコミットし、`resume` で記録を確定する。工程を保留する場合は作業ツリーを clean にして `defer` を使う。

   ```bash
   agent-skills workflow begin <実行フォルダ> <工程番号> [--check <キー>]
   agent-skills workflow candidate <実行フォルダ> [--path <変更したパス>]
   agent-skills workflow ready <実行フォルダ> <工程の確認.json> --review completed --review-record <レビュー実行フォルダ> [--delegated] [--note "<根拠>"]
   git --literal-pathspecs commit --only -m "<工程名>: <変更内容>" -- <確認済みのパス>...
   agent-skills workflow resume <実行フォルダ>
   ```
