## Antigravity での実行

未設定時の担当は Carbon。`/configure-reviews` で差分用担当を保存していればその組み合わせを使う。その回だけ担当を指定する場合は `--team`（複数可）を渡す。

```bash
agent-skills review new-run review-architecture <slug> [--team <担当>]
```

実行フォルダの `constraints.md` に決定済みの配置・責務・依存の制約を書く。比較対象の既存コードや文書は `--reference` で添える。

```bash
agent-skills review prepare <実行フォルダ> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--reference <参照ファイル>]
agent-skills review run <実行フォルダ> [--only <担当>] --effort <Rootの推論レベル> [--root-model <Rootのモデル名>] [--timeout <秒>]
agent-skills review record <実行フォルダ> root --effort <Rootの推論レベル> [--model <Rootのモデル名>]
```

`run` の前に、選んだ担当へ共有する範囲を `prompt.md` で確認する。全担当に Root の推論レベルを渡し、Gemini 以外が Root の場合は `--root-model` も渡す（修正箇所の再レビューは `followup-reviewer` で実行し `record` で記録する）。[起動・記録と再レビュー](references/review-workflow.md)・[担当と経路](references/reviewers.md) を参照する。
