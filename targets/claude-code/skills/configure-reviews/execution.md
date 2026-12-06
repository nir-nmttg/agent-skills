## Claude Code での実行

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/omni_review.py" show --product claude-code
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/omni_review.py" auto --product claude-code
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/omni_review.py" probe --product claude-code --effort "${CLAUDE_EFFORT:-high}"
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/omni_review.py" save --product claude-code --team <担当名...>
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/omni_review.py" save --product claude-code --plan <設計担当名...> --diff <差分担当名...>
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/omni_review.py" reset --product claude-code
```

`needs_agent` の担当は Agent ツールで確認する。対象担当に応じて `subagent_type` に `fable-reviewer` または `opus-reviewer` を指定し、`model` 引数は渡さず、`effort` には `probe` の出力にある `effective_effort` を渡す。入力は `${CLAUDE_SKILL_DIR}/assets/probe.md` の絶対パスだけとし、そのファイルだけを読んで回答するよう伝える。`OMNI_REVIEW_OK` と応答した担当を利用可能とする。
