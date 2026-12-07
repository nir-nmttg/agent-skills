## Antigravity での実行

未設定時の担当は Neon。`/configure-reviews` で実装用担当を保存していればその組み合わせを使う。その回だけ担当を指定する場合は `--team`（複数可）を渡す。

共有範囲（`--base` / `--commit` / `--path` 等）を明示して事前に確定できる通常レビューでは、短い依頼・受け入れ条件・既存契約は `--requirements '<要件>'` で直接渡して一時ファイル作成を省き、長文や複数入力はサンドボックス内の対象 checkout 外の一時ファイル（`/tmp` 等）へ用意して `--requirements-file <要件ファイル>` を使い、`exec` で作成・固定・並列実行を 1 コマンドで行える。範囲オプションを省略する場合や固定資料を確認してから外部送信したい場合は `--prepare-only` を付けるか、`new-run`・`prepare`・`run` を段階実行する。

```bash
agent-skills review exec review-changes <slug> --requirements '<要件>' [--team <担当>] [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>] [--prepare-only]
agent-skills review exec review-changes <slug> --requirements-file <要件ファイル> [--team <担当>] [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>] [--prepare-only]
```

段階実行・再試行・再レビューには次を使う（段階実行時は `new-run` のあとに実行フォルダの `requirements.md` へ依頼・受け入れ条件・既存契約を記入してから `prepare` する。一部担当の失敗時は `exec` を再実行せず同じ `<実行フォルダ>` に `run` を使う）。

```bash
agent-skills review new-run review-changes <slug> [--team <担当>]
agent-skills review prepare <実行フォルダ> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>]
agent-skills review run <実行フォルダ> [--only <担当>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>]
agent-skills review record <実行フォルダ> root --effort <Rootの推論レベル> --model <Rootのモデル名>
```

共有範囲はコマンド出力または `run.json` で確認する。全担当に Root の推論レベルと `--root-model <Rootのモデル名>` を渡す（修正箇所の再レビューは `followup-reviewer` で実行し `record` で記録する）。[起動・記録と再レビュー](references/review-workflow.md)・[担当と経路](references/reviewers.md) を参照する。
