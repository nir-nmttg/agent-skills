## Antigravity での実行

未設定時の担当は Neon。`/configure-reviews` で設計用担当を保存していればその組み合わせを使う。`--root-model <Rootのモデル名>` を渡すと、現在の Root が上位モデル（Carbon 等）のときに保存済み各社担当が自動で上位モデル（Carbon・Fable・Astra）に切り替わる。その回だけ担当一覧全体を上書きする場合は `--team`（複数可）を渡す。

短い要件や設計案は `--requirements '<要件>'`・`--design '<設計案>'` で直接渡して一時ファイル作成を省き、長文や複数入力（片方のみ長文との併用を含む）はサンドボックス内の対象 checkout 外の一時ファイル（`/tmp` 等）へ用意して `--requirements-file <要件ファイル>`・`--design-file <設計ファイル>` を使い、`exec` で作成・固定・並列実行を 1 コマンドで行える。固定資料を確認してから外部送信したい場合は `--prepare-only` を付けるか、`new-run`・`prepare`・`run` を段階実行する。

```bash
agent-skills review exec review-plan <slug> --requirements '<要件>' --design '<設計案>' [--team <担当>] [--cd <dir>] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>] [--prepare-only]
agent-skills review exec review-plan <slug> --requirements-file <要件ファイル> --design-file <設計ファイル> [--team <担当>] [--cd <dir>] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>] [--prepare-only]
```

段階実行・再試行・再レビューには次を使う（段階実行時は `new-run` のあとに実行フォルダの `requirements.md`・`design.md` を記入してから `prepare` する。一部担当の失敗時は `exec` を再実行せず同じ `<実行フォルダ>` に `run` を使う）。

```bash
agent-skills review new-run review-plan <slug> --root-model <Rootのモデル名> [--team <担当>]
agent-skills review prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>]
agent-skills review run <実行フォルダ> [--only <担当>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>]
agent-skills review record <実行フォルダ> root --effort <Rootの推論レベル> --model <Rootのモデル名>
```

共有範囲はコマンド出力または `run.json` で確認する。全担当に Root の推論レベルと `--root-model <Rootのモデル名>` を渡す（修正箇所の再レビューは `followup-reviewer` で実行し `record` で記録する）。[起動・記録と再レビュー](references/review-workflow.md)・[担当と経路](references/reviewers.md) を参照する。
