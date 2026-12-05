## Claude Code での実行

進捗とチェックポイントの管理には共通の `workflow.py` を使う。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/workflow.py" start --product claude-code [--cd <dir>] [--steps 1,3] <slug>
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/workflow.py" resume <実行フォルダ>
```

1. 開始前の探索を Claude 自身が行い、`exploration.md` に記録する。既存チェックを実行して基準 JSON を作り、`baseline` で記録する（長い確認は `delegate-verification` を使える）。

   ```bash
   python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/workflow.py" baseline <実行フォルダ> <変更前の確認.json>
   ```

2. 工程ごとに `begin` で開始時の SHA を記録する。実装を Haiku に任せるのは `delegate-implementation` の権限条件を満たす広く機械的な変更（多数の呼び出し元の置き換え、ファイルをまたぐ抽出、宣言の大量移動）に絞り、工程 5 を委任した場合は移動以外の変更がないことを差分で確かめる。

3. 変更したパスだけを `git add -- <変更したパス>` でステージし、`candidate` で候補を記録して影響範囲を確認する。確認結果 JSON は `{"tree": "<候補のツリーID>", "checks": {...}}` の形式で保存する。

4. 変更にレビュー対象が含まれる場合は `implementation-review` を `--uncommitted --source-head <工程のstart_head> --candidate-tree <candidate.tree>` で実行し、`omni-review-config` の保存設定（未設定時は Opus）の担当全員の完了を確認する。

5. `ready` で検証結果とレビュー実行フォルダを照合し、確認済みのパスだけを明示してコミットし、`resume` で記録を確定する。工程を保留する場合は作業ツリーを clean にして `defer` を使う。

   ```bash
   python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/workflow.py" begin <実行フォルダ> <工程番号> [--check <キー>]
   python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/workflow.py" candidate <実行フォルダ> [--path <変更したパス>]
   python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/workflow.py" ready <実行フォルダ> <工程の確認.json> --review completed --review-record <レビュー実行フォルダ> [--delegated] [--note "<根拠>"]
   git --literal-pathspecs commit --only -m "<工程名>: <変更内容>" -- <確認済みのパス>...
   python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/workflow.py" resume <実行フォルダ>
   ```
