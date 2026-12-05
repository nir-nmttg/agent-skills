---
name: architecture-alignment-review
description: "構造上の判断を含む変更で、配置・責務・依存の向きが既存設計に沿うか独立して確認する。"
argument-hint: "[--only fable|opus|astra|sol|neon] [--base <ref> | --commit <sha> | --uncommitted] [補足]"
allowed-tools: "Bash(bash *architecture-alignment-review/scripts/new-run.sh*), Bash(bash *architecture-alignment-review/scripts/prepare.sh*), Bash(bash *architecture-alignment-review/scripts/review.sh*), Read, Grep, Glob, Write(//**/artifacts/architecture-alignment-review/claude/**), Edit(//**/artifacts/architecture-alignment-review/claude/**)"
---

# 差分と既存設計の整合を確かめる

明示的に頼まれたとき、または処理の配置、責務、依存、共通化の判断が必要な変更で使う。実装作業では関連する確認の後、`implementation-review` を行う場合はその前に実施する。

1. 対象差分、既存の設計方針、意図した例外を整理する。
2. 独立したレビュアーに、既存の設計を基準に差分を比較してもらう。
3. 明文化された規則と実装上の慣習を区別し、比較対象と根拠を確かめて採否を決める。共通の採否・再レビュー基準は [レビュー指摘の採否](references/review-judgment.md) と [再レビューの要否と範囲](references/review-followup.md) に従う。

## Claude Code で実行する

通常は `omni-review-config` の差分用担当（未設定時は Opus）を使う。その回だけ担当を指定する場合は `--only` を渡す。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/new-run.sh" [--only <担当>] <slug>
```

`constraints.md` に利用者が決めた配置・責務・依存の制約を書く。同じ観点を一括整備で確認済みなら、その結果を使う。外部 CLI の担当が比較に使う資料は、対象の版から該当箇所を選び、パスと本文を実行フォルダの `references.md` に添える。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/prepare.sh" [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] <実行フォルダ>
```

`prompt.md` の対象範囲を確認し、[共通の起動手順](references/workflow.md) で `reviewers.json` の担当に渡す。外部 CLI 担当には次のコマンドを使う。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/review.sh" --only <担当> --effort "${CLAUDE_EFFORT}" <実行フォルダ>
```

修正後に再レビューが必要な場合は [再レビュー手順](references/followup.md) に従う。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/new-run.sh" --followup <前回の実行フォルダ> --only <確認する担当> <slug>-r<回>
```
