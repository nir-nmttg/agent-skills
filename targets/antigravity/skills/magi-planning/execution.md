## Antigravity での実行

`astra`（Codex CLI）・`carbon`（`agy` CLI）・`fable`（Claude Code CLI）の 3 体を外部 CLI で並列実行する。`--effort <Rootの推論レベル>` と `--root-model <Rootのモデル名>` を必ず指定し、事前確認（3/3 必須）で 1 体でも未ログイン・不在ならエラー停止するため認証後に再実行する。

通常は `exec` で実行フォルダ作成・3/3 事前確認・入力固定・3 CLI 並列実行までを 1 コマンドで完走する（事前確認のみ時は `--prepare-only`、長文は一時ファイルを用意して `--problem-file <パス>` / `--candidates-file <パス>` を指定可）。

```bash
agent-skills magi exec planning <slug> --problem '<課題と前提>' [--candidates '<粗い候補群>'] [--cd <dir>] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>] [--prepare-only]
```

段階実行（`new-run` 後に `problem.md` 等を編集して `prepare`）・一部失敗時の再試行（同じ `<実行フォルダ>` に対して未完了ユニットのみ実行）は次を使う。

```bash
agent-skills magi new-run planning <slug> --root-model <Rootのモデル名>
agent-skills magi prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名>
agent-skills magi run <実行フォルダ> [--only <ユニット>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>]
```

3/3 すべてが `completed` になったら `astra/answer.md`・`carbon/answer.md`・`fable/answer.md` を読み取り、実コードと照合した統合結果を返してこのターンで停止する。
