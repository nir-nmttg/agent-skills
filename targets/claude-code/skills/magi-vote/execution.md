## Claude Code での実行

プロファイルは単体時既定が `standard`（`opus`=`opus-reviewer`［`{{agent_model:opus-reviewer}}`］、`astra`=Codex CLI、`neon`=`agy` CLI）、`--profile deep` で `deep`（`fable`=`fable-planner`［`{{agent_model:fable-planner}}`］、`astra`=Codex CLI、`carbon`=`agy` CLI）を使う。1 社欠席時は `--absent <欠席社> --substitute <代理ユニット>`（代理候補に `claude` が選ばれれば `opus`=`opus-reviewer`［`{{agent_model:opus-reviewer}}`］／`fable`=`fable-planner`［`{{agent_model:fable-planner}}`］がネイティブ追加される）を指定する。`--from-run` 指定時は `--profile` と欠席・代理設定を省略すると引き継ぎ元の設定を継承するため、明示指定がない限り補わない（`--absent none` で通常 3 社構成へ戻せる）。

入口に応じて次のいずれかで入力を固定する（ゼロベース時は先に `planning` で 3/3 完了フォルダを作り、下の `--from-run` へ渡す。`--profile`・`--absent`・`--substitute` が指定されていれば `planning` に渡し、`vote` 側では省略して継承させる）。

```bash
# 1. 直前の magi-planning からの引き継ぎ（3 案を匿名化。--profile・欠席設定の省略時は引き継ぎ元を継承）
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" exec --product claude-code vote <slug> --from-run <planning実行フォルダ> [--profile <プロファイル>] [--absent <欠席社またはnone>] [--substitute <代理ユニット>] [--cd <dir>] [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}" --prepare-only

# 2. 手元の候補案を直接審判（対象 checkout 外の /tmp/<slug>-problem.md 等に用意するか、片方のみ標準入力 - または段階実行）
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" exec --product claude-code vote <slug> [--profile <プロファイル>] [--absent <欠席社>] [--substitute <代理ユニット>] --problem-file <課題ファイル> --candidates-file <候補ファイル> [--cd <dir>] [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}" --prepare-only

# 3. 段階実行（単体時は new-run 後に problem.md / candidates.md を編集。--from-run 時は candidates.md を編集せず problem.md のみ確認・編集してから prepare）
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" new-run --product claude-code vote <slug> [--profile <プロファイル>] [--absent <欠席社またはnone>] [--substitute <代理ユニット>] [--from-run <planning実行フォルダ>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}"
```

`prepare` の出力でプロファイル・各ユニットの `provider`・`effective_effort`・プロンプトパスを確認し、同じターンでネイティブ担当（`provider=agent` の全ユニット: 通常 1 体、自社欠席時 0 体、自社代理追加時 2 体並列）と外部 CLI 担当（1〜3 体）を並列起動する。
- ネイティブ担当（`opus`→`opus-reviewer`、`fable`→`fable-planner`）: 該当する各ユニットについて Agent ツールの `subagent_type` に対応するサブエージェントを指定し、`model` 引数は省略し、`effort` には `prepare` が出力した該当ユニットの `effective_effort` を渡して `<実行フォルダ>/prompt-<unit>.md` の絶対パスを渡す（`candidate_map` や出自は渡さない）。完了後に各ユニットを `record` で記録する（`record` の `--effort` には Root の `${CLAUDE_EFFORT}` を渡す）。
- 外部 CLI 担当（通常 2 体、自社欠席時 3 体、自社代理追加時 1 体）: 下の `run` を実行する（一部失敗時は未完了のみ再試行）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" run <実行フォルダ> [--only <ユニット>] --effort "${CLAUDE_EFFORT}" [--timeout <秒>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" record <実行フォルダ> <ネイティブ担当> --answer-file - --effort "${CLAUDE_EFFORT}"
```

失敗を記録する場合は `record <実行フォルダ> <ネイティブ担当> --failed --reason "<理由>" --effort "${CLAUDE_EFFORT}"` を使う。`status.json` で選択構成の 3/3 完了を確認後、外部 CLI 担当の `<unit>/answer.md`・（引き継ぎ時は `<実行フォルダ>/run.json` の `candidate_map`）を確認して評決を集計し、実コードと照合した統合計画を返してこのターンで停止する。
