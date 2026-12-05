## Codex で実行する

未設定時の担当は Sol。`$omni-review-config` で差分用の担当を保存してあれば、その組み合わせで実行する。

```bash
python3 -I -S -B <review.py> prepare architecture-alignment-review <入力ファイル> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted]
python3 -I -S -B <review.py> run <実行フォルダ> [--only <担当>] [--effort <level>]
```

実行前に固定した入力と担当を確認し、[起動・再試行の手順](references/run.md) に従う。
