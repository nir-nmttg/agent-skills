---
name: implementation-review
description: "実装差分の動作や回帰を Neon・Opus・Sol が独立してレビューする。"
---

# 実装の差分をレビューする

動作、テスト、スキル指示、文書の意味が変わり、差分から不具合・回帰・要件漏れを見つけられるときに使う。差分に判断材料がない場合、意味を変えない修正、Git 管理外の対象、またはユーザーが省くよう頼んだ場合は自動起動を省く。

実装作業では必要なテスト・型チェック・lint の後、完了報告・コミット・PR の前に行う。

1. 要件、差分の範囲、確認内容をまとめ、独立レビュアーに渡す。
2. 要件との食い違いと指摘が起きる条件・影響を対象コードで調べる。採否は [レビュー指摘の採否](references/review-judgment.md) に従い、判断と必要な追試を記録する。
3. 採用した指摘を直したら影響範囲を確かめる。再レビューの要否・範囲・上限は [再レビューの要否と範囲](references/review-followup.md) を使う。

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
