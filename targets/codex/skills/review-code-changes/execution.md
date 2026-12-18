## Codex での実行

未設定時の担当は Astra。`$configure-reviews` の実装用設定を使い、単発指定は `--team`（複数可）を渡す。

`exec --prepare-only` で実行フォルダ作成と入力固定を 1 コマンドで行える。要件は対象 checkout 外の一時ファイル（`/tmp/<slug>-requirements.md` 等）に用意して `--requirements-file <要件ファイル>` で渡す。

```bash
agent-skills review --product codex exec changes <slug> --requirements-file <要件ファイル> [--team <担当>] [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>] --prepare-only
```

段階実行する場合は `new-run` 後に `requirements.md` を記入して `prepare` する。

```bash
agent-skills review --product codex new-run changes <slug> [--team <担当>]
agent-skills review --product codex prepare <実行フォルダ> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>]
```

出力か `run.json` で共有範囲と [担当](references/reviewers.md) を確認し、[起動・記録の手順](references/review-workflow.md) に従ってサブエージェントと外部 CLI 担当を同じターンで並列起動する。

```bash
agent-skills review --product codex run <実行フォルダ> [--only <担当>] [--effort <level>] [--timeout <秒>]
agent-skills review --product codex record <実行フォルダ> <自社担当> [--effort <level>]
```
