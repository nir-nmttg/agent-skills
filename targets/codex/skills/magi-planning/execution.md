## Codex での実行

`astra` はサブエージェント `astra-reviewer`（`{{agent_model:astra-reviewer}}`）、外部 CLI 2 体はプロファイル既定の `standard` で `neon`（`agy` CLI）・`opus`（Claude Code CLI）、`--profile deep` で `carbon`（`agy` CLI）・`fable`（Claude Code CLI）を実行する。1 社欠席時は `--absent <欠席社> --substitute <代理ユニット>`（代理に `sol` を選んだ場合はサブエージェント `sol-planner`［`{{agent_model:sol-planner}}`］をネイティブ追加）を指定する。事前確認（3/3 必須）で 1 体でも未ログイン・不在ならエラー停止するため、案内に従って認証後に再実行するか、欠席・代理の切り替えをユーザーに確認する。

`exec --prepare-only` で実行フォルダ作成・3/3 事前確認・入力固定を 1 コマンドで行える（課題・候補は対象 checkout 外の一時ファイル `/tmp/<slug>-problem.md` 等に用意して `--problem-file <課題ファイル>` / `--candidates-file <候補ファイル>` で渡す。段階実行する場合は下の `new-run` と `prepare` を使う）。

```bash
agent-skills magi --product codex exec planning <slug> [--profile <プロファイル>] [--absent <欠席社>] [--substitute <代理ユニット>] --problem-file <課題ファイル> [--candidates-file <候補ファイル>] [--cd <dir>] [--reference <参照ファイル>] [--effort <level>] --prepare-only
agent-skills magi --product codex new-run planning <slug> [--profile <プロファイル>] [--absent <欠席社>] [--substitute <代理ユニット>]
agent-skills magi --product codex prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>] [--effort <level>]
```

`prepare` の出力でプロファイル・各ユニットの `provider`・`effective_effort`・プロンプトパスを確認し、同じターンでネイティブ担当（`provider=agent` の全ユニット: 通常 1 体、自社欠席時 0 体、`sol` 代理追加時 2 体並列）と外部 CLI 担当（1〜3 体）を並列起動する。
- ネイティブ担当（`astra`→`astra-reviewer`、`sol`→`sol-planner`）: 該当する各ユニットについて対応するサブエージェントに `<実行フォルダ>/prompt-<unit>.md` の絶対パスを渡し、`model` は変更せず、`reasoning_effort` には `prepare` が出力した該当ユニットの `effective_effort` を指定する。完了後に各ユニットを `record` で記録する（`record` の `--effort` には Root の推論レベルを渡す）。
- 外部 CLI 担当（通常 2 体、自社欠席時 3 体、`sol` 代理追加時 1 体）: 下の `run` を実行する（一部失敗時は `--only <ユニット>` またはそのまま `run` で未完了のみ再試行）。

```bash
agent-skills magi --product codex run <実行フォルダ> [--only <ユニット>] [--effort <level>] [--timeout <秒>]
agent-skills magi --product codex record <実行フォルダ> <ネイティブ担当> [--answer-file <回答ファイル>] [--effort <level>]
```

失敗を記録する場合は `record <実行フォルダ> <ネイティブ担当> --failed --reason "<理由>"` を使う。`status.json` で選択構成の 3/3 すべてが `completed` になったら外部 CLI 担当の `<unit>/answer.md` を確認し、ネイティブ担当の返答・実コードと照合して統合結果を返してこのターンで停止する。
