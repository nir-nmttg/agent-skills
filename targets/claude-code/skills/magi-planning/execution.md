## Claude Code での実行

`fable` は固定サブエージェント `fable-planner`（`{{agent_model:fable-planner}}`、既定推論レベル `{{agent_effort:fable-planner}}`）、`astra` は Codex CLI、`carbon` は `agy` CLI で実行する。事前確認（3/3 必須）で 1 体でも未ログイン・不在ならエラー停止するため、指示に従ってログイン後に再実行する。

対象 checkout 外の一時ファイル（`/tmp/<slug>-problem.md` 等）で `--problem-file <課題ファイル>`（任意で `--candidates-file <候補ファイル>`、標準入力 `-` は片方のみ可）を渡し、`exec --prepare-only` で作成・事前確認・入力固定を 1 コマンドで行える（実行フォルダのファイルを直接編集する場合は下の段階実行を使う）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" exec --product claude-code planning <slug> --problem-file <課題ファイル> [--candidates-file <候補ファイル>] [--cd <dir>] [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}" --prepare-only
```

段階実行では `new-run` が出力した実行フォルダの `problem.md`（必要に応じて `candidates.md`）を編集してから `prepare` を実行する。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" new-run --product claude-code planning <slug>
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}"
```

`prepare` の出力で各ユニットの `effective_effort` とプロンプトパスを確認し、同じターンで `fable-planner` と外部 CLI 2 体（`astra`・`carbon`）を並列起動する。
- `fable`: Agent ツールの `subagent_type` に `fable-planner` を指定し、`model` 引数は省略し、`effort` には `prepare` が出力した `fable` の `effective_effort` を渡して `<実行フォルダ>/prompt-fable.md` の絶対パスを渡す。完了後に `record` で記録する。
- `astra`・`carbon`: 下の `run` を実行する（一部失敗時は `--only <ユニット>` またはそのまま `run` で未完了のみ再試行）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" run <実行フォルダ> [--only <ユニット>] --effort "${CLAUDE_EFFORT}" [--timeout <秒>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" record <実行フォルダ> fable --answer-file - --effort "${CLAUDE_EFFORT}"
```

失敗を記録する場合は `record <実行フォルダ> fable --failed --reason "<理由>" --effort "${CLAUDE_EFFORT}"` を使う。3/3 すべてが `completed` になったら `astra/answer.md` と `carbon/answer.md` を Read し、`fable-planner` の返答・実コードと照合して統合結果を返してこのターンで停止する。
