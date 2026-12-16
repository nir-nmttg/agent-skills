## Claude Code での実行

`fable` は `fable-planner`（`{{agent_model:fable-planner}}`、既定 `{{agent_effort:fable-planner}}`）、`astra` は Codex CLI、`carbon` は `agy` CLI で実行する。

入口に応じて次のいずれかで入力を固定する（ゼロベース時は先に `planning` で 3/3 完了フォルダを作り、下の `--from-run` へ渡す）。

```bash
# 1. 直前の magi-planning からの引き継ぎ（3 案を匿名化）
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" exec --product claude-code debate <slug> --from-run <planning実行フォルダ> [--cd <dir>] [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}" --prepare-only

# 2. 手元の候補案を直接審判（対象 checkout 外の /tmp/<slug>-problem.md 等に用意するか、片方のみ標準入力 - または段階実行）
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" exec --product claude-code debate <slug> --problem-file <課題ファイル> --candidates-file <候補ファイル> [--cd <dir>] [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}" --prepare-only

# 3. 段階実行（単体時は new-run 後に problem.md / candidates.md を編集。--from-run 時は candidates.md を編集せず problem.md のみ確認・編集してから prepare）
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" new-run --product claude-code debate <slug> [--from-run <planning実行フォルダ>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}"
```

`prepare` の出力で各ユニットの `effective_effort` とプロンプトパスを確認し、同じターンで `fable-planner` と外部 CLI 2 体（`astra`・`carbon`）を並列起動する。
- `fable`: Agent ツールの `subagent_type` に `fable-planner` を指定し、`model` 引数は省略し、`effort` には `prepare` が出力した `fable` の `effective_effort` を渡して `<実行フォルダ>/prompt-fable.md` の絶対パスを渡す（`candidate_map` や出自は渡さない）。
- `astra`・`carbon`: 下の `run` を実行する（一部失敗時は未完了のみ再試行）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" run <実行フォルダ> [--only <ユニット>] --effort "${CLAUDE_EFFORT}" [--timeout <秒>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" record <実行フォルダ> fable --answer-file - --effort "${CLAUDE_EFFORT}"
```

3/3 完了後、`astra/answer.md`・`carbon/answer.md`・（引き継ぎ時は `<実行フォルダ>/run.json` の `candidate_map`）を確認して評決を集計し、実コードと照合した統合計画を返してこのターンで停止する。
