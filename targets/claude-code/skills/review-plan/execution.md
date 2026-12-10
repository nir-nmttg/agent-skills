## Claude Code での実行

未設定時の担当は Opus（`/configure-reviews` で変更可）。`--root-model <Rootのモデル名>` で上位モデル自動切替、単発の担当一覧上書きには `--team`（複数可）を使う。

`--requirements` / `--design`、または `--requirements-file` / `--design-file`（標準入力 `-` は片方のみ）で渡し、`exec --prepare-only` で 1 コマンド準備できる（2 ファイルを新規編集する場合は下の段階実行を使う）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" exec --product claude-code plan <slug> --requirements '<要件>' --design '<設計案>' --root-model <Rootのモデル名> [--team <担当>] [--cd <dir>] [--reference <参照ファイル>] --prepare-only
```

段階実行では `new-run` が出力した実行フォルダの `requirements.md`（要件と制約）・`design.md`（設計案・根拠・未確認の前提）を書いてから `prepare` を実行する。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" new-run --product claude-code plan <slug> --root-model <Rootのモデル名> [--team <担当>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>]
```

コマンド出力または `run.json` で共有範囲と担当を確認し、[起動・記録と再レビュー](references/review-workflow.md)・[担当と経路](references/reviewers.md) に沿って並列起動する（一部失敗時は `exec` を再実行せず同じ `<実行フォルダ>` に `run` を使う）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" run <実行フォルダ> [--only <担当>] --effort "${CLAUDE_EFFORT}" [--timeout <秒>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" record <実行フォルダ> <自社担当> --effort "${CLAUDE_EFFORT}"
```
