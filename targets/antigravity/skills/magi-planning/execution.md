## Antigravity での実行

全ユニット（`astra`・`sol`=Codex CLI、`neon`・`carbon`=`agy` CLI、`opus`・`fable`=Claude Code CLI）を外部 CLI で並列実行する。各ラウンドで `--effort <Rootの推論レベル>` と `--root-model <Rootのモデル名>` を渡す。

選んだ工程に対応するコマンドを使う。独立立案の `--scope .` は共有範囲に合わせて変更・省略する。

```bash
# 独立立案
agent-skills magi --product antigravity exec planning <slug> [--profile <プロファイル>] [--absent <欠席社>] [--substitute <代理ユニット>] --problem-file <課題ファイル> [--candidates-file <候補ファイル>] [--cd <dir>] --scope . [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>] [--prepare-only]

# 立案結果の評決（完了した立案フォルダを指定）
agent-skills magi --product antigravity exec vote <slug> --from-run <立案の実行フォルダ> [--problem-file <追加決定を反映した課題ファイル>] [--profile <プロファイル>] [--absent <欠席社またはnone>] [--substitute <代理ユニット>] [--cd <dir>] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>] [--prepare-only]

# 指定案の評決（比較する複数案を指定）
agent-skills magi --product antigravity exec vote <slug> [--profile <プロファイル>] [--absent <欠席社>] [--substitute <代理ユニット>] --problem-file <課題ファイル> --candidates-file <候補ファイル> [--cd <dir>] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>] [--prepare-only]
```

`exec` は既定で 1 ラウンド分を並列実行する。`--prepare-only` を付けると入力固定で止まる。入力確認後の起動や未完了分の再試行には、該当ラウンドの実行フォルダを指定して `run` を使う。

```bash
agent-skills magi --product antigravity run <実行フォルダ> [--only <ユニット>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>]
```
