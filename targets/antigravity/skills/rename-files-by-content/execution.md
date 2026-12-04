`SKILL_DIR` はこのスキルの実体の絶対パスとする。対象フォルダ内の文書の読み取りには、Antigravity で使える形式別の閲覧機能を使う。別々のコマンド呼び出しでは `RUN` と `TARGET` を設定し直すか実際の絶対パスを使う。

| 操作 | コマンド |
| --- | --- |
| 準備 | `bash "$SKILL_DIR/scripts/new-rename-files-run.sh"` |
| 列挙 | `python3 "$SKILL_DIR/scripts/rename-files-by-content.py" inventory "$TARGET" > "$RUN/plan.json"` |
| プレビュー | `python3 "$SKILL_DIR/scripts/rename-files-by-content.py" apply "$RUN/plan.json" > "$RUN/preview.jsonl"` |
| 適用 | `python3 "$SKILL_DIR/scripts/rename-files-by-content.py" apply "$RUN/plan.json" --apply > "$RUN/result.jsonl"` |
