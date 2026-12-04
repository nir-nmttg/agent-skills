## Antigravity で実行する

実行フォルダを作り、`requirements.md` と `design.md` に要件・設計・根拠・未確認の前提を書きます。

```bash
python3 -I -S -B <review.py> new-run plan-review <slug>
python3 -I -S -B <review.py> prepare <実行フォルダ> [--cd <作業場所>] [--reference <参照ファイル>]
python3 -I -S -B <review.py> run <実行フォルダ> [--only carbon|fable|astra] --effort <現在の Root の推論レベル>
```

複数の参照資料は `--reference` を繰り返します。差分のない設計レビューでは `requirements.md` と `design.md` を必ず記入します。実行前に `prompt.md` を読み、共有範囲とモデルを確認してください。

担当、利用条件、同一入力・権限の扱いは `references/workflow.md` と `references/reviewers.md` に従います。
