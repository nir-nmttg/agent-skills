各操作にスキル内のラッパーを使う。別々のコマンド呼び出しでは `RUN` と `TARGET` を設定し直すか実際の絶対パスを使う。

| 操作 | コマンド |
| --- | --- |
| 準備 | `bash "${CLAUDE_SKILL_DIR}/scripts/run.sh" new-run` |
| 列挙 | `bash "${CLAUDE_SKILL_DIR}/scripts/run.sh" inventory "$TARGET" > "$RUN/plan.json"` |
| プレビュー | `bash "${CLAUDE_SKILL_DIR}/scripts/run.sh" apply "$RUN/plan.json" > "$RUN/preview.jsonl"` |
| 適用 | `bash "${CLAUDE_SKILL_DIR}/scripts/run.sh" apply "$RUN/plan.json" --apply > "$RUN/result.jsonl"` |
