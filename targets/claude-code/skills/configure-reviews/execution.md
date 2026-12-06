## Claude Code での実行

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/omni_review.py" show claude-code
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/omni_review.py" auto claude-code
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/probe.py" claude-code --effort "${CLAUDE_EFFORT:-high}"
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/omni_review.py" save claude-code --plan <設計担当名...> --diff <差分担当名...>
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/omni_review.py" reset claude-code
```

`needs_agent` の担当は Agent ツールで確認する。`subagent_type: opus-reviewer` を指定し、`model` 引数は渡さず、`effort` は親に合わせる（空・`auto` は `high`）。入力は `${CLAUDE_SKILL_DIR}/assets/probe.md` の絶対パスだけとし、そのファイルだけを読んで回答するよう伝える。`OMNI_REVIEW_OK` と応答した担当を利用可能とする。
