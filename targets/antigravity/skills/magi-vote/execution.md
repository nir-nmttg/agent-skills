## Antigravity での実行

単体時既定の `standard` では `astra`（Codex CLI）・`neon`（`agy` CLI）・`opus`（Claude Code CLI）、`--profile deep` では `astra`（Codex CLI）・`carbon`（`agy` CLI）・`fable`（Claude Code CLI）の 3 体を外部 CLI で並列実行する。1 社欠席時は `--absent <欠席社> --substitute <代理ユニット>`（控え候補: `sol`［Codex CLI］・`neon`/`carbon`［`agy` CLI］・`opus`/`fable`［Claude Code CLI］）を指定する。`--from-run` 指定時は `--profile` と欠席・代理設定を省略すると引き継ぎ元の設定を継承するため、明示指定がない限り補わない（`--absent none` で通常 3 社構成へ戻せる）。`--effort <Rootの推論レベル>` と `--root-model <Rootのモデル名>` を必ず指定し、事前確認（3/3 必須）を通過した 3 ユニットの完了を必須とする。

入口に応じて `exec` で作成・固定・3 CLI 並列実行を 1 コマンドで完走できる（ゼロベース時は先に `planning` で 3/3 完了フォルダを作り、下の `--from-run` へ渡す。`--profile`・`--absent`・`--substitute` が指定されていれば `planning` に渡し、`vote` 側では省略して継承させる。手元の候補案を直接渡す場合は対象 checkout 外の一時ファイル `/tmp/<slug>-problem.md`・`/tmp/<slug>-candidates.md` 等を用意する）。

```bash
agent-skills magi --product antigravity exec vote <slug> --from-run <planning実行フォルダ> [--profile <プロファイル>] [--absent <欠席社またはnone>] [--substitute <代理ユニット>] [--cd <dir>] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>] [--prepare-only]
agent-skills magi --product antigravity exec vote <slug> [--profile <プロファイル>] [--absent <欠席社>] [--substitute <代理ユニット>] --problem-file <課題ファイル> --candidates-file <候補ファイル> [--cd <dir>] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>] [--prepare-only]
```

段階実行（`new-run` 後に編集して `prepare`）・一部失敗時の再試行（同じ `<実行フォルダ>` へ `run`）は次を使う。

```bash
agent-skills magi --product antigravity new-run vote <slug> [--profile <プロファイル>] [--absent <欠席社またはnone>] [--substitute <代理ユニット>] [--from-run <planning実行フォルダ>] --root-model <Rootのモデル名>
agent-skills magi --product antigravity prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名>
agent-skills magi --product antigravity run <実行フォルダ> [--only <ユニット>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>]
```

`status.json` で選択構成の 3/3 完了を確認後、各ユニットの `<unit>/answer.md`・（引き継ぎ時は `<実行フォルダ>/run.json` の `candidate_map`）を確認し、評決集計と実コード照合に基づく最終実装計画を返してこのターンで停止する。
