---
name: review-implementation-approach
description: "実装方法・データ構造・移行などの設計判断と前提を、提案・実装前に独立レビューする。"
argument-hint: "[--team <担当> ...] [--cd <dir>] [設計書のパス] [補足]"
allowed-tools: "Bash(python3 -I -S -B *review-implementation-approach/scripts/review.py*), Read, Grep, Glob, Write(//**/artifacts/review-implementation-approach/claude-code/**), Edit(//**/artifacts/review-implementation-approach/claude-code/**)"
---

# 実装方針をレビューする

設計レビューの依頼を受けたときや、設計判断を伴う案を提示・実装する前に使う。方針が一通りの場合やレビュー不要の指定がある場合は自動起動しない。

1. 指定の設計書か会話中の最新案を使う。計画・実装の依頼で案がなければ、調査をもとに方針と根拠をまとめる。レビューだけの依頼で対象が不明なら確認する。
2. 要件・利用前提・対象外・決定事項を `requirements.md`、案と根拠を `design.md` にまとめる。根拠となる checkout 内のファイルは `--reference` で添え、全担当に同じ資料と Root の推論レベルを渡す。
3. 要件と根拠を照合して [指摘の採否](references/review-judgment.md) と [再レビューの要否](references/review-followup.md) を判断する。
4. 採用した指摘を反映し、依頼に応じて案を提示するか実装に進む。レビューだけの依頼では原案を保ち、指摘と修正案を返す。

## Claude Code での実行

未設定時の担当は Opus（`/configure-reviews` で変更可）。単発で担当を指定する場合は `--team`（複数可）を使う。

対象 checkout 外の一時ファイル（`/tmp/<slug>-requirements.md`・`/tmp/<slug>-design.md` 等）に用意した `--requirements-file <要件ファイル>` / `--design-file <設計ファイル>`（標準入力 `-` は片方のみ可）で渡し、`exec --prepare-only` で 1 コマンド準備できる（実行フォルダの 2 ファイルを新規編集する場合は下の段階実行を使う）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" exec --product claude-code plan <slug> --requirements-file <要件ファイル> --design-file <設計ファイル> [--team <担当>] [--cd <dir>] [--reference <参照ファイル>] --prepare-only
```

段階実行では `new-run` が出力した実行フォルダの `requirements.md`（要件と制約）・`design.md`（設計案・根拠・未確認の前提）を書いてから `prepare` を実行する。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" new-run --product claude-code plan <slug> [--team <担当>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>]
```

出力か `run.json` で共有範囲と [担当](references/reviewers.md) を確認し、[起動・記録の手順](references/review-workflow.md) に従ってサブエージェントと外部 CLI 担当を同じターンで並列起動する。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" run <実行フォルダ> [--only <担当>] --effort "${CLAUDE_EFFORT}" [--timeout <秒>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" record <実行フォルダ> <自社担当> --effort "${CLAUDE_EFFORT}"
```
