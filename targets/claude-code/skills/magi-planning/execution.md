## Claude Code での実行

プロファイル既定は `standard`（`opus`=`opus-reviewer`［`{{agent_model:opus-reviewer}}`］、`astra`=Codex CLI、`neon`=`agy` CLI）、`--profile deep` 指定時は `deep`（`fable`=`fable-planner`［`{{agent_model:fable-planner}}`］、`astra`=Codex CLI、`carbon`=`agy` CLI）を使う。1 社欠席時は `--absent <欠席社> --substitute <代理ユニット>`（代理候補に `claude` が選ばれれば `opus`=`opus-reviewer`［`{{agent_model:opus-reviewer}}`］／`fable`=`fable-planner`［`{{agent_model:fable-planner}}`］がネイティブ追加される）を指定する。事前確認（3/3 必須）で 1 体でも未ログイン・不在ならエラー停止するため、指示に従ってログイン後に再実行するか、欠席・代理の切り替えをユーザーに確認する。

対象 checkout 外の一時ファイル（`/tmp/<slug>-problem.md` 等）で `--problem-file <課題ファイル>`（任意で `--candidates-file <候補ファイル>`、標準入力 `-` は片方のみ可）を渡し、`exec --prepare-only` で作成・事前確認・入力固定を 1 コマンドで行える（実行フォルダのファイルを直接編集する場合は下の段階実行を使う）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" exec --product claude-code planning <slug> [--profile <プロファイル>] [--absent <欠席社>] [--substitute <代理ユニット>] --problem-file <課題ファイル> [--candidates-file <候補ファイル>] [--cd <dir>] [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}" --prepare-only
```

段階実行では `new-run` が出力した実行フォルダの `problem.md`（必要に応じて `candidates.md`）を編集してから `prepare` を実行する。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" new-run --product claude-code planning <slug> [--profile <プロファイル>] [--absent <欠席社>] [--substitute <代理ユニット>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}"
```

`prepare` の出力でプロファイル・各ユニットの `provider`・`effective_effort`・プロンプトパスを確認し、同じターンでネイティブ担当（`provider=agent` の全ユニット: 通常 1 体、自社欠席時 0 体、自社代理追加時 2 体並列）と外部 CLI 担当（1〜3 体）を並列起動する。
- ネイティブ担当（`opus`→`opus-reviewer`、`fable`→`fable-planner`）: 該当する各ユニットについて Agent ツールの `subagent_type` に対応するサブエージェントを指定し、`model` 引数は省略し、`effort` には `prepare` が出力した該当ユニットの `effective_effort` を渡して `<実行フォルダ>/prompt-<unit>.md` の絶対パスを渡す。完了後に各ユニットを `record` で記録する（`record` の `--effort` には Root の `${CLAUDE_EFFORT}` を渡す）。
- 外部 CLI 担当（通常 2 体、自社欠席時 3 体、自社代理追加時 1 体）: 下の `run` を実行する（一部失敗時は `--only <ユニット>` またはそのまま `run` で未完了のみ再試行）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" run <実行フォルダ> [--only <ユニット>] --effort "${CLAUDE_EFFORT}" [--timeout <秒>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" record <実行フォルダ> <ネイティブ担当> --answer-file - --effort "${CLAUDE_EFFORT}"
```

失敗を記録する場合は `record <実行フォルダ> <ネイティブ担当> --failed --reason "<理由>" --effort "${CLAUDE_EFFORT}"` を使う。`status.json` で選択構成の 3/3 すべてが `completed` になったら外部 CLI 担当の `<unit>/answer.md` を Read し、ネイティブ担当の返答・実コードと照合して統合結果を返してこのターンで停止する。
