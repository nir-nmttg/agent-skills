---
name: review-plan
description: "複数の選択肢や前提判断を含む設計案・実装計画を提示または実装する前に必ず起動し、独立レビューで要件と根拠を確かめる。"
---

# 設計や実装計画をレビューする

レビューを明示的に頼まれたとき、または実装方法・データ・移行などの選択を含む案を提示・実装する前に使う。一通りの方針しかない変更や、ユーザーがレビュー不要とした場合は自動では起動しない。

1. 指定された設計書か会話中の最新案を対象にし、要件と決定済みの事項をそろえる。案がなければ対象を確認する。
2. 独立したレビュアーに同じ固定入力を渡し、判断の理由と前提を確かめてもらう。担当は `configure-reviews` の設計用設定に従い、全担当に Root の推論レベルを渡す。
3. 要件ごとの意見が食い違う場合は、該当箇所と根拠を照らして判断する。採否は [レビュー指摘の採否](references/review-judgment.md)、再レビューは [再レビューの要否と範囲](references/review-followup.md) に従う。
4. 計画を作成中なら採用した指摘を案に反映する。レビューだけの依頼では原文を保ち、指摘と変更案を返す。

## Antigravity での実行

未設定時の担当は Carbon。`/configure-reviews` で設計用担当を保存していればその組み合わせを使う。その回だけ担当を指定する場合は `--team`（複数可）を渡す。

```bash
agent-skills review new-run review-plan <slug> [--team <担当>]
```

実行フォルダの `requirements.md` に要件と制約、`design.md` に設計案・根拠・未確認の前提を書く。既存の設計やコードと比較する資料は `--reference` で添える。

```bash
agent-skills review prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>]
agent-skills review run <実行フォルダ> [--only <担当>] --effort <Rootの推論レベル> [--root-model <Rootのモデル名>] [--timeout <秒>]
agent-skills review record <実行フォルダ> root --effort <Rootの推論レベル> [--model <Rootのモデル名>]
```

`run` の前に、選んだ担当へ共有する範囲を `prompt.md` で確認する。全担当に Root の推論レベルを渡し、Gemini 以外が Root の場合は `--root-model` も渡す（修正箇所の再レビューは `followup-reviewer` で実行し `record` で記録する）。[起動・記録と再レビュー](references/review-workflow.md)・[担当と経路](references/reviewers.md) を参照する。

以下はネットワーク・認証・ホーム配下の設定・Git 一時領域へのアクセスが必要なため、サンドボックス外（ホスト）で実行する: `agent-skills review`
