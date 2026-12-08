## Codex での実行

未設定時の担当は Sol。`$configure-reviews` で設計用担当を保存していればその組み合わせを使う。`--root-model <Rootのモデル名>` を渡すと、現在の Root が上位モデル（Astra 等）のときに保存済み各社担当が自動で上位モデル（Astra・Fable・Carbon）に切り替わる。その回だけ担当一覧全体を上書きする場合は `--team`（複数可）を渡す。

短い要件や設計案は `--requirements '<要件>'`・`--design '<設計案>'` で直接渡して一時ファイル作成を省き、長文や複数入力（片方のみ長文との併用を含む）はサンドボックス内の対象 checkout 外の一時ファイル（`/tmp` 等）へ用意して `--requirements-file <要件ファイル>`・`--design-file <設計ファイル>` を使うと、`exec --prepare-only` で実行フォルダ作成と入力固定を 1 コマンドで行える（段階的に行う場合は `new-run`・`prepare` を使う）。

```bash
agent-skills review exec review-plan <slug> --requirements '<要件>' --design '<設計案>' --root-model <Rootのモデル名> [--team <担当>] [--cd <dir>] [--reference <参照ファイル>] --prepare-only
agent-skills review exec review-plan <slug> --requirements-file <要件ファイル> --design-file <設計ファイル> --root-model <Rootのモデル名> [--team <担当>] [--cd <dir>] [--reference <参照ファイル>] --prepare-only
```

段階実行の場合は、`new-run` が出力した実行フォルダの `requirements.md` に要件と制約、`design.md` に設計案・根拠・未確認の前提を書いてから `prepare` を実行する。

```bash
agent-skills review new-run review-plan <slug> --root-model <Rootのモデル名> [--team <担当>]
agent-skills review prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>]
```

コマンド出力または `run.json` で共有範囲と担当を確認し、[起動・記録と再レビュー](references/review-workflow.md)・[担当と経路](references/reviewers.md) に沿って自社担当（サブエージェント）と外部 CLI 担当を同じターンで並列起動する（一部担当の失敗時は `exec` を再実行せず同じ `<実行フォルダ>` に `run` を使う）。

```bash
agent-skills review run <実行フォルダ> [--only <担当>] [--effort <level>] [--timeout <秒>]
agent-skills review record <実行フォルダ> <自社担当> [--effort <level>]
```
