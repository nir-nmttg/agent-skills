## Claude Code での実行

別々のコマンド呼び出しでは `RUN` と `TARGET` を設定し直すか実際の絶対パスを使う。

| 操作 | コマンド |
| --- | --- |
| 準備 | `bash "${CLAUDE_SKILL_DIR}/scripts/new-rename-files-run.sh"` |
| 列挙 | `python3 "${CLAUDE_SKILL_DIR}/scripts/rename-files.py" inventory "$TARGET" > "$RUN/plan.json"` |
| プレビュー | `python3 "${CLAUDE_SKILL_DIR}/scripts/rename-files.py" apply "$RUN/plan.json" > "$RUN/preview.jsonl"` |
| 適用 | `python3 "${CLAUDE_SKILL_DIR}/scripts/rename-files.py" apply "$RUN/plan.json" --apply > "$RUN/result.jsonl"` |

ユーザーから明示指定があった場合のみ、列挙に `--recursive`、プレビューと適用の両方に `--allow-no-date` を付けられる。
