---
name: plan-review
description: "設計案や実装計画に複数の選択肢や前提判断があるとき、独立したレビューで要件と根拠を確かめる。"
---

# 設計や実装計画をレビューする

レビューを明示的に頼まれたとき、または実装方法・データ・移行などの選択を含む案を提示・実装する前に使う。一通りの方針しかない変更や、ユーザーがレビュー不要とした場合は自動では起動しない。

1. 指定された設計書か会話中の最新案を対象にし、要件と決定済みの事項をそろえる。案がなければ対象を確認する。
2. 独立したレビュアーに案を渡し、判断の理由と前提を確かめてもらう。
3. 要件ごとの意見が食い違う場合は、該当箇所と根拠を照らして判断する。採否は [レビュー指摘の採否](references/review-judgment.md)、再レビューは [再レビューの要否と範囲](references/review-followup.md) に従う。
4. 計画を作成中なら採用した指摘を案に反映する。レビューだけの依頼では原文を保ち、指摘と変更案を返す。

## Antigravity で実行する

担当は保存した組み合わせを使う。未設定時は Carbon が担当する。

```bash
python3 -I -S -B <review.py> new-run plan-review <slug>
```

要件を `requirements.md`、設計・根拠・未確認の前提を `design.md` に書く。

```bash
python3 -I -S -B <review.py> prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>]
python3 -I -S -B <review.py> run <実行フォルダ> [--only <担当>] --effort <Rootの推論レベル>
```

`run` の前に、選んだ担当へ共有する範囲を `prompt.md` で確認する。全担当に Root の推論レベルを渡す（モデルの上限を超える場合はそのモデルの上限で実行される）。[実行結果と再レビュー](references/workflow.md)・[担当と認証](references/reviewers.md) を参照する。
