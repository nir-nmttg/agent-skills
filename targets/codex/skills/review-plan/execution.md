## Codex での実行

未設定時の担当は Sol。`$configure-reviews` の設計用設定を使い、`--root-model <Rootのモデル名>` を渡すと Root が上位モデル（Astra 等）のときに保存済み各社担当が上位モデルへ自動切替される（単発上書きは `--team` 複数可）。

`exec --prepare-only` で実行フォルダ作成と入力固定を 1 コマンドで行える。長文は対象 checkout 外の一時ファイル（`/tmp` 等）に用意して `--requirements-file <ファイル>`・`--design-file <ファイル>` で渡せる（片方のみ併用可）。

```bash
agent-skills review exec plan <slug> --requirements '<要件>' --design '<設計案>' --root-model <Rootのモデル名> [--team <担当>] [--cd <dir>] [--reference <参照ファイル>] --prepare-only
```

段階実行する場合は `new-run` 後に `requirements.md`・`design.md` を記入して `prepare` する。

```bash
agent-skills review new-run plan <slug> --root-model <Rootのモデル名> [--team <担当>]
agent-skills review prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>]
```

コマンド出力または `run.json` で共有範囲と担当を確認し、[起動・記録と再レビュー](references/review-workflow.md)・[担当と経路](references/reviewers.md) に沿って自社担当（サブエージェント）と外部 CLI 担当を同じターンで並列起動する（一部担当の失敗時は `exec` を再実行せず同じ `<実行フォルダ>` に `run` を使う）。

```bash
agent-skills review run <実行フォルダ> [--only <担当>] [--effort <level>] [--timeout <秒>]
agent-skills review record <実行フォルダ> <自社担当> [--effort <level>]
```
