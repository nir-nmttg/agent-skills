## Antigravity で実行する

実行フォルダを作り、`requirements.md` に依頼と受け入れ条件を書きます。`prepare` は指定した範囲の差分と変更後のテキストファイルを固定入力へ含めます。

```bash
python3 -I -S -B <review.py> new-run implementation-review <slug>
python3 -I -S -B <review.py> prepare <実行フォルダ> [--cd <checkout>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--reference <参照ファイル>]
python3 -I -S -B <review.py> run <実行フォルダ> [--only neon|opus|sol] --effort <現在の Root の推論レベル>
```

実行前に `prompt.md` の diff・参照コード・作業指示が適切か確認します。大きい変更は `--path` で対象ファイルに絞り、不要なファイルや機密情報を送らないでください。レビュー中に対象 checkout を変更しないでください。

候補レビューで既承認の tree と工程開始時の HEAD がある場合は、`prepare` に `--candidate-tree <approved.tree> --source-head <state.head>` を渡します。スクリプトは Git から取り直した候補 tree と一致しない場合に停止します。

担当、利用条件、同一入力・権限の扱いは `references/workflow.md` と `references/reviewers.md` に従います。
