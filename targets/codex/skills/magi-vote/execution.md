## Codex での実行

`astra` はサブエージェント `astra-reviewer`（`{{agent_model:astra-reviewer}}`）、外部 CLI 2 体は単体時既定の `standard` で `neon`（`agy` CLI）・`opus`（Claude Code CLI）、`--profile deep` で `carbon`（`agy` CLI）・`fable`（Claude Code CLI）を実行する。`--from-run` 指定時は `--profile` を省略すると引き継ぎ元のプロファイルを継承するため、明示指定がない限り `--profile` を補わない。

入口に応じて次のいずれかで入力を固定する（ゼロベース時は先に `planning` で 3/3 完了フォルダを作り、下の `--from-run` へ渡す。`--profile` が指定されていれば `planning` に同じ値を渡し、`vote` 側では省略して継承させる。手元の候補案を直接渡す場合は対象 checkout 外の一時ファイル `/tmp/<slug>-problem.md`・`/tmp/<slug>-candidates.md` 等を用意する）。

```bash
agent-skills magi --product codex exec vote <slug> --from-run <planning実行フォルダ> [--profile <プロファイル>] [--cd <dir>] [--reference <参照ファイル>] [--effort <level>] --prepare-only
agent-skills magi --product codex exec vote <slug> [--profile <プロファイル>] --problem-file <課題ファイル> --candidates-file <候補ファイル> [--cd <dir>] [--reference <参照ファイル>] [--effort <level>] --prepare-only
agent-skills magi --product codex new-run vote <slug> [--profile <プロファイル>] [--from-run <planning実行フォルダ>]
agent-skills magi --product codex prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>] [--effort <level>]
```

`prepare` の出力でプロファイル・各ユニットの `effective_effort`・プロンプトパスを確認し、同じターンで `astra-reviewer` と外部 CLI 2 体を並列起動する。
- `astra`: サブエージェント `astra-reviewer` に `<実行フォルダ>/prompt-astra.md` の絶対パスを渡し、`model` は変更せず、`reasoning_effort` には `prepare` が出力した `astra` の `effective_effort` を指定する（`candidate_map` や出自は渡さない）。完了後に `record` で記録する（`record` の `--effort` には Root の推論レベルを渡す）。
- 外部 CLI 2 体（`standard` は `neon`・`opus`、`deep` は `carbon`・`fable`）: 下の `run` を実行する（一部失敗時は未完了のみ再試行）。

```bash
agent-skills magi --product codex run <実行フォルダ> [--only <ユニット>] [--effort <level>] [--timeout <秒>]
agent-skills magi --product codex record <実行フォルダ> astra [--answer-file <回答ファイル>] [--effort <level>]
```

失敗を記録する場合は `record <実行フォルダ> astra --failed --reason "<理由>"` を使う。`status.json` で選択プロファイルの 3/3 完了を確認後、外部 CLI 2 体の `<unit>/answer.md`・（引き継ぎ時は `<実行フォルダ>/run.json` の `candidate_map`）を確認して評決を集計し、実コードと照合した統合計画を返してこのターンで停止する。
