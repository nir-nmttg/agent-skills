## Antigravity 固有の読み取り専用確認

```bash
bash <スキルの実体>/scripts/check.sh
```

`agy -p /skills --output-format json` が報告する実際の採用元と `model_invocable`、設定済みの global skill リンク、レビュー担当一覧とその担当に必要なローカル CLI・認証状態を確認する。レビュー担当の設定がない場合も既定の担当一覧で確認できる。モデルやレビューは起動しないため、モデルの実行権限と課金を伴う本体 workflow は未確認と報告する。同名の skill が別の場所から採用されている場合は競合として示す。
