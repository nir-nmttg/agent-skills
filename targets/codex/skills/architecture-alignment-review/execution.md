## Codex で実行する

未設定時の担当は Sol。`$omni-review-config` で差分用の担当を保存してあれば、その組み合わせで実行する。

```bash
python3 -I -S -B <review.py> prepare architecture-alignment-review <入力ファイル> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted]
```

実行前に `prompt.md` と `review.json` の担当を確認し、[起動・記録の手順](references/run.md) で自社担当（サブエージェント）と外部 CLI 担当を並列起動する。外部 CLI 担当には次を使う。

```bash
python3 -I -S -B <review.py> run <実行フォルダ> --only <外部担当> [--effort <level>]
```

自社サブエージェントの返答は `<実行フォルダ>/<担当>/answer.md` に保存し、`record` で完了を記録する。

```bash
python3 -I -S -B <review.py> record <実行フォルダ> <自社担当> [--effort <level>]
```
