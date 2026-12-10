## Claude Code での実行

スクリプト引数には `org:`・`repo:` 等の GitHub 検索修飾子のみを渡し、`[種類]` の絞り込みは出力表示時に行う。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/github-todo.sh" [org:<組織> | repo:<所有者>/<名前>]
```
