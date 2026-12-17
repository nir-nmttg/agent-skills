## Claude Code での実行

未設定時の担当は Opus（`/configure-reviews` で変更可）。単発で担当を指定する場合は `--team`（複数可）を使う。

依頼・受け入れ条件・既存契約を対象 checkout 外の一時ファイル（`/tmp/<slug>-requirements.md` 等）の `--requirements-file <要件ファイル>` または標準入力（`--requirements-file -`）で渡し、`exec --prepare-only` で 1 コマンド準備できる（実行フォルダの要件ファイルを編集して渡す場合は下の段階実行を使う）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" exec --product claude-code changes <slug> --requirements-file <要件ファイル> [--team <担当>] [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>] --prepare-only
```

段階実行では `new-run` が出力した実行フォルダの `requirements.md` に依頼・受け入れ条件・既存契約を書いてから `prepare` を実行する。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" new-run --product claude-code changes <slug> [--team <担当>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" prepare <実行フォルダ> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>]
```

出力か `run.json` で共有範囲と [担当](references/reviewers.md) を確認し、[起動・記録の手順](references/review-workflow.md) に従ってサブエージェントと外部 CLI 担当を同じターンで並列起動する。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" run <実行フォルダ> [--only <担当>] --effort "${CLAUDE_EFFORT}" [--timeout <秒>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" record <実行フォルダ> <自社担当> --effort "${CLAUDE_EFFORT}"
```
