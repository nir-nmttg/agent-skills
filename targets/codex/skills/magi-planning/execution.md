## Codex での実行

OpenAI 系ユニット（`astra`=`astra-reviewer`［`{{agent_model:astra-reviewer}}`］、`sol`=`sol-planner`［`{{agent_model:sol-planner}}`］）はサブエージェント、他社ユニット（`neon`・`carbon`=`agy` CLI、`opus`・`fable`=Claude Code CLI）は外部 CLI で実行する。

選んだ工程に対応するコマンドを使う。独立立案の `--scope .` は共有範囲に合わせて変更・省略する。

```bash
# 独立立案
agent-skills magi --product codex exec planning <slug> [--profile <プロファイル>] [--absent <欠席社>] [--substitute <代理ユニット>] --problem-file <課題ファイル> [--candidates-file <候補ファイル>] [--cd <dir>] --scope . [--reference <参照ファイル>] [--effort <level>] --prepare-only

# 立案結果の評決（完了した立案フォルダを指定）
agent-skills magi --product codex exec vote <slug> --from-run <立案の実行フォルダ> [--problem-file <追加決定を反映した課題ファイル>] [--profile <プロファイル>] [--absent <欠席社またはnone>] [--substitute <代理ユニット>] [--cd <dir>] [--reference <参照ファイル>] [--effort <level>] --prepare-only

# 指定案の評決（比較する複数案を指定）
agent-skills magi --product codex exec vote <slug> [--profile <プロファイル>] [--absent <欠席社>] [--substitute <代理ユニット>] --problem-file <課題ファイル> --candidates-file <候補ファイル> [--cd <dir>] [--reference <参照ファイル>] [--effort <level>] --prepare-only
```

各ラウンドの `exec --prepare-only` で入力を固定し、出力の `provider`・`effective_effort`・プロンプトパスを確認する。そのラウンドのネイティブ担当（`provider=agent`）と外部 CLI 担当を同じターンで並列起動する。
- ネイティブ担当（`astra`→`astra-reviewer`、`sol`→`sol-planner`）: 該当する各ユニットについて対応するサブエージェントに `<実行フォルダ>/prompt-<unit>.md` の絶対パスを渡し、`model` は変更せず、`reasoning_effort` にはそのユニットの `effective_effort` を指定する。完了後に各ユニットを `record` で記録する（`record` の `--effort` には Root の推論レベルを渡す）。
- 外部 CLI 担当: 同じラウンドの実行フォルダで下の `run` を実行する。

```bash
agent-skills magi --product codex run <実行フォルダ> [--only <ユニット>] [--effort <level>] [--timeout <秒>]
agent-skills magi --product codex record <実行フォルダ> <ネイティブ担当> [--answer-file <回答ファイル>] [--effort <level>]
```

ネイティブ担当の失敗は `record <実行フォルダ> <ネイティブ担当> --failed --reason "<理由>"` で記録する。
