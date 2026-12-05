## Antigravity での実行

未設定時の担当は Neon。`/omni-review-config` で差分用担当を保存していればその組み合わせを使う。その回だけ担当を指定する場合は `--team`（複数可）を渡す。スクリプトはこのスキルのディレクトリを基準に `scripts/review.py` を実行する。

```bash
python3 -I -S -B scripts/review.py new-run --product antigravity architecture-alignment-review <slug> [--team <担当>]
```

実行フォルダの `constraints.md` に決定済みの配置・責務・依存の制約を書く。比較対象の既存コードや文書は `--reference` で添える。

```bash
python3 -I -S -B scripts/review.py prepare <実行フォルダ> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--reference <参照ファイル>]
python3 -I -S -B scripts/review.py run <実行フォルダ> [--only <担当>] --effort <Rootの推論レベル>
```

`run` の前に、選んだ担当へ共有する範囲を `prompt.md` で確認する。全担当に Root の推論レベルを渡す（上限を超える場合は対象モデルの上限で実行される）。[起動・記録と再レビュー](references/review-workflow.md)・[担当と経路](references/reviewers.md) を参照する。
