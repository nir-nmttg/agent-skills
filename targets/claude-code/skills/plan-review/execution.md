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
