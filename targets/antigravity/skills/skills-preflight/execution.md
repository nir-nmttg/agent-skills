## Antigravity での実行

このスキルのディレクトリを基準に `scripts/check.sh` を実行する。

```bash
bash scripts/check.sh
```

`agy -p /skills --output-format json` が報告する実際の採用元と `model_invocable`、設定済みの global skill リンク、保存済みのレビュー担当一覧と必要なローカル CLI・認証状態を確認する。モデルやレビューは起動しないため、モデルの実行権限と課金を伴う本体 workflow は未確認と報告する。同名の skill が別の場所から採用されている場合は競合として示し、不足への対処コマンドを案内する。
