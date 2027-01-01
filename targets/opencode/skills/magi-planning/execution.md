## OpenCode での実行

全ユニット（`astra`=Codex CLI、`opus`・`fable`=Claude Code CLI、`neon`・`carbon`=`agy` CLI）を外部 CLI で並列実行する。推論ティアは **`T3` 固定**（`standard` は全員 `high`、`deep` は Astra・Fable が `high`・Carbon が `medium`、既定タイムアウト 15 分）のため `--effort` は省略できる（記録用に `--root-model <Rootのモデル名>` は任意指定可）。

選んだ工程に対応するコマンドを使う。独立立案の `--scope .` は共有範囲に合わせて変更・省略する。

```bash
# 独立立案
agent-skills magi --product opencode exec planning <slug> [--profile <プロファイル>] --problem-file <課題ファイル> [--cd <dir>] --scope . [--reference <参照ファイル>] [--root-model <Rootのモデル名>] [--timeout <秒>] [--prepare-only]

# 立案結果の評決（完了した立案フォルダを指定）
agent-skills magi --product opencode exec vote <slug> --from-run <立案の実行フォルダ> [--problem-file <追加決定を反映した課題ファイル>] [--cd <dir>] [--reference <参照ファイル>] [--root-model <Rootのモデル名>] [--timeout <秒>] [--prepare-only]

# 指定案の評決（比較する複数案を指定）
agent-skills magi --product opencode exec vote <slug> [--profile <プロファイル>] --problem-file <課題ファイル> --candidates-file <候補ファイル> [--cd <dir>] [--reference <参照ファイル>] [--root-model <Rootのモデル名>] [--timeout <秒>] [--prepare-only]
```

`exec` は既定で 1 ラウンド分を並列実行する。`--prepare-only` を付けると入力固定で止まる。入力確認後の起動や未完了分の再試行には、該当ラウンドの実行フォルダを指定して `run` を使う。

```bash
agent-skills magi --product opencode run <実行フォルダ> [--timeout <秒>]
```

- 課題・候補案・共有範囲のコードは外部プロバイダ（OpenAI / Anthropic / Google）へ送信される。秘密情報を含めないこと。
- `shell` ツールの実行が時間超過でバックグラウンドへ自動移行した場合は、完了通知を待ち、同じコマンドを再実行しない。
