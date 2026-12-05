---
name: plan-review
description: "設計案や実装計画に複数の選択肢や前提判断があるとき、独立したレビューで要件と根拠を確かめる。"
argument-hint: "[--only fable|opus|astra|sol|carbon] [--cd <dir>] [設計書のパス] [補足]"
allowed-tools: "Bash(bash *plan-review/scripts/new-run.sh*), Bash(bash *plan-review/scripts/prepare.sh*), Bash(bash *plan-review/scripts/review.sh*), Read, Grep, Glob, Write(//**/artifacts/plan-review/claude/**), Edit(//**/artifacts/plan-review/claude/**)"
---

# 設計や実装計画をレビューする

レビューを明示的に頼まれたとき、または実装方法・データ・移行などの選択を含む案を提示・実装する前に使う。一通りの方針しかない変更や、ユーザーがレビュー不要とした場合は自動では起動しない。

1. 指定された設計書か会話中の最新案を対象にし、要件と決定済みの事項をそろえる。案がなければ対象を確認する。
2. 独立したレビュアーに案を渡し、判断の理由と前提を確かめてもらう。
3. 要件ごとの意見が食い違う場合は、該当箇所と根拠を照らして判断する。採否は [レビュー指摘の採否](references/review-judgment.md)、再レビューは [再レビューの要否と範囲](references/review-followup.md) に従う。
4. 計画を作成中なら採用した指摘を案に反映する。レビューだけの依頼では原文を保ち、指摘と変更案を返す。

## Claude Code で実行する

通常は `omni-review-config` の設計用担当（未設定時は Fable）を使う。その回だけ担当を指定する場合は `--only` を渡す。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/new-run.sh" [--only <担当>] <slug>
```

`requirements.md` に要件と制約、`design.md` に設計案・根拠・未確認の前提を書く。外部 CLI の担当が比較に使う資料は、対象の版から該当箇所を選び、パスと本文を実行フォルダの `references.md` に添える。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/prepare.sh" [--cd <dir>] <実行フォルダ>
```

`prompt.md` の対象範囲を確認し、[共通の起動手順](references/workflow.md) で `reviewers.json` の担当に渡す。外部 CLI 担当には次のコマンドを使う。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/review.sh" --only <担当> --effort "${CLAUDE_EFFORT}" <実行フォルダ>
```

修正後に再レビューが必要な場合は [再レビュー手順](references/followup.md) に従う。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/new-run.sh" --followup <前回の実行フォルダ> --only <確認する担当> <slug>-r<回>
```
