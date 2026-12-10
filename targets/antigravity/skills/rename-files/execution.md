## Antigravity での実行

実行フォルダの準備には `agent-skills rename-run` を使い、列挙・プレビュー・適用はこのスキルのディレクトリを基準に `scripts/rename-files.py` を実行する。対象フォルダ内の文書の読み取りには、Antigravity で使える形式別の閲覧機能を使う。別々のコマンド呼び出しでは `RUN` と `TARGET` を設定し直すか実際の絶対パスを使う。

| 操作 | コマンド |
| --- | --- |
| 準備 | `agent-skills rename-run` |
| 列挙 | `python3 scripts/rename-files.py inventory "$TARGET" > "$RUN/plan.json"` |
| プレビュー | `python3 scripts/rename-files.py apply "$RUN/plan.json" > "$RUN/preview.jsonl"` |
| 適用 | `python3 scripts/rename-files.py apply "$RUN/plan.json" --apply > "$RUN/result.jsonl"` |

ユーザーから明示指定があった場合のみ、列挙に `--recursive`、プレビューと適用の両方に `--allow-no-date` を付けられる。
