---
name: plan-review
description: "設計案や実装計画を Carbon・Fable・Astra が独立してレビューする。"
---

# 設計や実装計画をレビューする

レビューを明示的に頼まれたとき、または実装方法・データ・移行などの選択を含む案を提示・実装する前に使う。一通りの方針しかない変更や、ユーザーがレビュー不要とした場合は自動では起動しない。

1. 指定された設計書か会話中の最新案を対象にし、要件と決定済みの事項をそろえる。案がなければ対象を確認する。
2. 独立したレビュアーに案を渡し、判断の理由と前提を確かめてもらう。
3. 要件ごとの意見が食い違う場合は、該当箇所と根拠を照らして判断する。採否は [レビュー指摘の採否](references/review-judgment.md)、再レビューは [再レビューの要否と範囲](references/review-followup.md) に従う。
4. 計画を作成中なら採用した指摘を案に反映する。レビューだけの依頼では原文を保ち、指摘と変更案を返す。

## Antigravity で実行する

実行フォルダを作り、`requirements.md` と `design.md` に要件・設計・根拠・未確認の前提を書きます。

```bash
python3 -I -S -B <review.py> new-run plan-review <slug>
python3 -I -S -B <review.py> prepare <実行フォルダ> [--cd <作業場所>] [--reference <参照ファイル>]
python3 -I -S -B <review.py> run <実行フォルダ> [--only carbon|fable|astra] --effort <現在の Root の推論レベル>
```

複数の参照資料は `--reference` を繰り返します。差分のない設計レビューでは `requirements.md` と `design.md` を必ず記入します。実行前に `prompt.md` を読み、共有範囲とモデルを確認してください。

担当、利用条件、同一入力・権限の扱いは `references/workflow.md` と `references/reviewers.md` に従います。
