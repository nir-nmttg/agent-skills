---
name: implementation-review
description: "動作・テスト・指示・文書の意味を変える Git 差分を、完了報告・コミット・PR の前に独立レビューする。"
argument-hint: "[--only fable|opus|astra|sol|neon | --team <reviewer> ...] [--base <ref> | --commit <sha> | --uncommitted] [補足]"
allowed-tools: "Bash(bash *implementation-review/scripts/new-run.sh*), Bash(bash *implementation-review/scripts/prepare.sh*), Bash(bash *implementation-review/scripts/review.sh*), Read, Grep, Glob, Write(//**/artifacts/implementation-review/claude/**), Edit(//**/artifacts/implementation-review/claude/**)"
---

# 実装の差分をレビューする

動作、テスト、スキル指示、文書の意味が変わり、差分から不具合・回帰・要件漏れを見つけられるときに使う。差分に判断材料がない場合、意味を変えない修正、Git 管理外の対象、またはユーザーが省くよう頼んだ場合は自動起動を省く。

実装作業では必要なテスト・型チェック・lint の後、完了報告・コミット・PR の前に行う。

1. 要件、差分の範囲、確認内容をまとめ、独立レビュアーに渡す。
2. 要件との食い違いと指摘が起きる条件・影響を対象コードで調べる。採否は [レビュー指摘の採否](references/review-judgment.md) に従い、判断と必要な追試を記録する。
3. 採用した指摘を直したら影響範囲を確かめる。再レビューの要否・範囲・上限は [再レビューの要否と範囲](references/review-followup.md) を使う。

## Claude Code で実行する

通常は `omni-review-config` の差分用担当（未設定時は Opus）を使う。その回だけ担当を指定する場合は `--only` を渡す。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/new-run.sh" [--only <担当>] <slug>
```

`requirements.md` に要件、受け入れ条件、既存契約を書く。対象になるテスト・画面確認・設計適合レビューを先に済ませる。外部 CLI の担当が比較に使う資料は、対象の版から該当箇所を選び、パスと本文を実行フォルダの `references.md` に添える。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/prepare.sh" [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] <実行フォルダ>
```

`prompt.md` の対象範囲を確認し、[共通の起動手順](references/workflow.md) で `reviewers.json` の担当に渡す。外部 CLI 担当には次のコマンドを使う。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/review.sh" --only <担当> --effort "${CLAUDE_EFFORT}" <実行フォルダ>
```

Haiku に委任した変更のレビュー結果が0件なら完了を保留し、利用者に確認する。修正後に再レビューが必要な場合は [再レビュー手順](references/followup.md) に従う。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/new-run.sh" --followup <前回の実行フォルダ> --only <確認する担当> <slug>-r<回>
```
