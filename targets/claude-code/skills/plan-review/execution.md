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
