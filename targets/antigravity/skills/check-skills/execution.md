## Antigravity での実行

`agent-skills check-skills --product antigravity` を実行する。

```bash
agent-skills check-skills --product antigravity
```

`agent-skills` が `PATH` で解決できない場合だけ、このスキルのディレクトリを基準に次をサンドボックス外（ホスト）で実行して状態と対処を確認する（`agent-skills` が見つかった後の失敗は原因を報告する）。

```bash
python3 -I -S -B scripts/check_skills.py
```

`agy -p /skills --output-format json` が報告する実際の採用元と `model_invocable`、設定済みの global skills・agents リンク、共有ディレクトリ（`~/.agents/skills/`）との衝突、専用 CLI (`agent-skills`) の配置・`PATH`・設定（`cli.json` の導入済み CLI 製品）、保存済みのレビュー担当一覧と必要なローカル CLI・認証状態を確認する。モデルやレビューは起動しないため、モデルの実行権限と課金を伴う本体 workflow は未確認と報告する。同名の skill が別の場所から採用されている場合は競合として示し、不足への対処コマンドを案内する。
