## Codex での実行

未設定時の担当は Sol。`$configure-reviews` で実装用担当を保存していればその組み合わせを使う。その回だけ担当を指定する場合は `--team`（複数可）を渡す。

短い依頼・受け入れ条件・既存契約は `--requirements '<要件>'` で直接渡して一時ファイル作成を省き、長文や複数入力はサンドボックス内の対象 checkout 外の一時ファイル（`/tmp` 等）へ用意して `--requirements-file <要件ファイル>` を使うと、`exec --prepare-only` で実行フォルダ作成と入力固定を 1 コマンドで行える（段階的に行う場合は `new-run`・`prepare` を使う）。

```bash
agent-skills review exec review-changes <slug> --requirements '<要件>' [--team <担当>] [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>] --prepare-only
agent-skills review exec review-changes <slug> --requirements-file <要件ファイル> [--team <担当>] [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>] --prepare-only
```

段階実行の場合は、`new-run` が出力した実行フォルダの `requirements.md` に依頼・受け入れ条件・既存契約を書いてから `prepare` を実行する。

```bash
agent-skills review new-run review-changes <slug> [--team <担当>]
agent-skills review prepare <実行フォルダ> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>]
```

コマンド出力または `run.json` で共有範囲と担当を確認し、[起動・記録と再レビュー](references/review-workflow.md)・[担当と経路](references/reviewers.md) に沿って自社担当（サブエージェント）と外部 CLI 担当を同じターンで並列起動する（一部担当の失敗時は `exec` を再実行せず同じ `<実行フォルダ>` に `run` を使う）。

```bash
agent-skills review run <実行フォルダ> [--only <担当>] [--effort <level>] [--timeout <秒>]
agent-skills review record <実行フォルダ> <自社担当> [--effort <level>]
```
