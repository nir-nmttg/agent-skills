## Antigravity で実行する

担当は保存した組み合わせを使う。未設定時は Neon が担当する。

```bash
python3 -I -S -B <review.py> new-run architecture-alignment-review <slug>
```

配置・責務・依存について決定済みの制約を `constraints.md` に書く。既存の設計と比較するためのコードや文書を `--reference` で添える。

```bash
python3 -I -S -B <review.py> prepare <実行フォルダ> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--reference <参照ファイル>]
python3 -I -S -B <review.py> run <実行フォルダ> [--only <担当>] --effort <Rootの推論レベル>
```

`run` の前に、選んだ担当へ共有する範囲を `prompt.md` で確認する。全担当に Root の推論レベルを渡す（モデルの上限を超える場合はそのモデルの上限で実行される）。[実行結果と再レビュー](references/workflow.md)・[担当と認証](references/reviewers.md) を参照する。
