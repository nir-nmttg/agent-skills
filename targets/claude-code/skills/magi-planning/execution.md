## Claude Code での実行

Anthropic 系ユニット（`opus`=`opus-reviewer`［`{{agent_model:opus-reviewer}}`］、`fable`=`fable-planner`［`{{agent_model:fable-planner}}`］）はサブエージェント、他社ユニット（`astra`=Codex CLI、`neon`・`carbon`=`agy` CLI）は外部 CLI で実行する。

選んだ工程に対応するコマンドを使う。独立立案の `--scope .` は共有範囲に合わせて変更・省略する。

```bash
# 独立立案
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" exec --product claude-code planning <slug> [--profile <プロファイル>] --problem-file <課題ファイル> [--cd <dir>] --scope . [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}" --prepare-only

# 立案結果の評決（完了した立案フォルダを指定）
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" exec --product claude-code vote <slug> --from-run <立案の実行フォルダ> [--problem-file <追加決定を反映した課題ファイル>] [--cd <dir>] [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}" --prepare-only

# 指定案の評決（比較する複数案を指定）
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" exec --product claude-code vote <slug> [--profile <プロファイル>] --problem-file <課題ファイル> --candidates-file <候補ファイル> [--cd <dir>] [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}" --prepare-only
```

各ラウンドの `exec --prepare-only` で入力を固定し、出力の `provider`・`effective_effort`・プロンプトパスを確認する。そのラウンドのネイティブ担当（`provider=agent`）と外部 CLI 担当を同じターンで並列起動する。
- ネイティブ担当（`opus`→`opus-reviewer`、`fable`→`fable-planner`）: 該当するユニットについて Agent ツールの `subagent_type` に対応するサブエージェントを指定し、`model` 引数は省略し、`effort` にはそのユニットの `effective_effort` を指定する。入力には `<実行フォルダ>/prompt-<unit>.md` の絶対パスを渡す。完了後に `record` で記録する。
- 外部 CLI 担当: 同じラウンドの実行フォルダで下の `run` を実行する（10 分を超える場合があるため `run_in_background` でバックグラウンド起動し、完了通知を待つ）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" run <実行フォルダ> [--timeout <秒>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" record <実行フォルダ> <ネイティブ担当> --answer-file -
```

ネイティブ担当の失敗は `record <実行フォルダ> <ネイティブ担当> --failed --reason "<理由>"` で記録する。
