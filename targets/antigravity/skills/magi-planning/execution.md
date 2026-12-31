## Antigravity での実行

プロファイル既定の `standard` では `astra`（Codex CLI）・`neon`（`agy` CLI）・`opus`（Claude Code CLI）、`--profile deep` では `astra`（Codex CLI）・`carbon`（`agy` CLI）・`fable`（Claude Code CLI）の 3 体を外部 CLI で並列実行する。1 社欠席時は `--absent <欠席社> --substitute <代理ユニット>`（控え候補: `sol`［Codex CLI］・`neon`/`carbon`［`agy` CLI］・`opus`/`fable`［Claude Code CLI］）を指定する。`--effort <Rootの推論レベル>` と `--root-model <Rootのモデル名>` を必ず指定し、事前確認（3/3 必須）で 1 体でも未ログイン・不在ならエラー停止するため認証後に再実行するか、欠席・代理の切り替えをユーザーに確認する。

通常は `exec` で実行フォルダ作成・3/3 事前確認・入力固定・3 CLI 並列実行までを 1 コマンドで完走する（事前確認のみ時は `--prepare-only`、課題・候補は対象 checkout 外の一時ファイル `/tmp/<slug>-problem.md` 等を用意して `--problem-file <課題ファイル>` / `--candidates-file <候補ファイル>` で渡す）。

```bash
agent-skills magi --product antigravity exec planning <slug> [--profile <プロファイル>] [--absent <欠席社>] [--substitute <代理ユニット>] --problem-file <課題ファイル> [--candidates-file <候補ファイル>] [--cd <dir>] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>] [--prepare-only]
```

段階実行（`new-run` 後に `problem.md` 等を編集して `prepare`）・一部失敗時の再試行（同じ `<実行フォルダ>` に対して未完了ユニットのみ実行）は次を使う。

```bash
agent-skills magi --product antigravity new-run planning <slug> [--profile <プロファイル>] [--absent <欠席社>] [--substitute <代理ユニット>] --root-model <Rootのモデル名>
agent-skills magi --product antigravity prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名>
agent-skills magi --product antigravity run <実行フォルダ> [--only <ユニット>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>]
```

`status.json` で選択構成の 3/3 すべてが `completed` になったら各ユニットの `<unit>/answer.md` を読み取り、実コードと照合した統合結果を返してこのターンで停止する。
