---
name: plan-review
description: "複数の選択肢や前提判断を含む設計案・実装計画を提示または実装する前に必ず起動し、独立レビューで要件と根拠を確かめる。"
argument-hint: "[--team <担当> ...] [--cd <dir>] [設計書のパス] [補足]"
allowed-tools: "Bash(python3 -I -S -B *plan-review/scripts/review.py*), Read, Grep, Glob, Write(//**/artifacts/plan-review/claude-code/**), Edit(//**/artifacts/plan-review/claude-code/**)"
---

# 設計や実装計画をレビューする

レビューを明示的に頼まれたとき、または実装方法・データ・移行などの選択を含む案を提示・実装する前に使う。一通りの方針しかない変更や、ユーザーがレビュー不要とした場合は自動では起動しない。

1. 指定された設計書か会話中の最新案を対象にし、要件と決定済みの事項をそろえる。案がなければ対象を確認する。
2. 独立したレビュアーに同じ固定入力を渡し、判断の理由と前提を確かめてもらう。担当は `omni-review-config` の設計用設定に従い、全担当に Root の推論レベルを渡す。
3. 要件ごとの意見が食い違う場合は、該当箇所と根拠を照らして判断する。採否は [レビュー指摘の採否](references/review-judgment.md)、再レビューは [再レビューの要否と範囲](references/review-followup.md) に従う。
4. 計画を作成中なら採用した指摘を案に反映する。レビューだけの依頼では原文を保ち、指摘と変更案を返す。

## Claude Code での実行

未設定時の担当は Fable。`/omni-review-config` で設計用担当を保存していればその組み合わせを使う。その回だけ担当を指定する場合は `--team`（複数可）を渡す。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" new-run --product claude-code plan-review <slug> [--team <担当>]
```

実行フォルダの `requirements.md` に要件と制約、`design.md` に設計案・根拠・未確認の前提を書く。既存の設計やコードと比較する資料は `--reference` で添える。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>]
```

`prompt.md` の共有範囲と `run.json` の担当を確認し、[起動・記録と再レビュー](references/review-workflow.md)・[担当と経路](references/reviewers.md) に沿って自社担当（Agent）と外部 CLI 担当を並列起動する。外部 CLI 担当の実行と自社担当の記録には次を使う。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" run <実行フォルダ> [--only <担当>] --effort "${CLAUDE_EFFORT}"
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" record <実行フォルダ> <自社担当> --effort "${CLAUDE_EFFORT}"
```
