## Codex での実行

`astra` はサブエージェント `astra-reviewer`、`carbon` は `agy` CLI、`fable` は Claude Code CLI で実行する。

入口に応じて次のいずれかで入力を固定する（ゼロベース時は先に `planning` で 3/3 完了フォルダを作り、下の `--from-run` へ渡す。手元の候補案を直接渡す場合は対象 checkout 外の一時ファイル `/tmp/<slug>-problem.md`・`/tmp/<slug>-candidates.md` 等を用意する）。

```bash
agent-skills magi --product codex exec debate <slug> --from-run <planning実行フォルダ> [--cd <dir>] [--reference <参照ファイル>] [--effort <level>] --prepare-only
agent-skills magi --product codex exec debate <slug> --problem-file <課題ファイル> --candidates-file <候補ファイル> [--cd <dir>] [--reference <参照ファイル>] [--effort <level>] --prepare-only
agent-skills magi --product codex new-run debate <slug> [--from-run <planning実行フォルダ>]
agent-skills magi --product codex prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>] [--effort <level>]
```

`prepare` の出力で各ユニットの `effective_effort` とプロンプトパスを確認し、同じターンで `astra-reviewer` と外部 CLI 2 体（`carbon`・`fable`）を並列起動する。
- `astra`: サブエージェント `astra-reviewer` に `<実行フォルダ>/prompt-astra.md` の絶対パスを渡し、`model` は変更せず、`reasoning_effort` には `prepare` が出力した `astra` の `effective_effort` を指定する（`candidate_map` や出自は渡さない）。
- `carbon`・`fable`: 下の `run` を実行する（一部失敗時は未完了のみ再試行）。

```bash
agent-skills magi --product codex run <実行フォルダ> [--only <ユニット>] [--effort <level>] [--timeout <秒>]
agent-skills magi --product codex record <実行フォルダ> astra [--answer-file <回答ファイル>] [--effort <level>]
```

3/3 完了後、`carbon/answer.md`・`fable/answer.md`・（引き継ぎ時は `<実行フォルダ>/run.json` の `candidate_map`）を確認して評決を集計し、実コードと照合した統合計画を返してこのターンで停止する。
