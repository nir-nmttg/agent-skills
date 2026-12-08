## Claude Code での実行

未設定時の担当は Opus。`/configure-reviews` で設計用担当を保存していればその組み合わせを使う。`--root-model <Rootのモデル名>` を渡すと、現在の Root が上位モデル（Fable 等）のときに保存済み各社担当が自動で上位モデル（Fable・Astra・Carbon）に切り替わる。その回だけ担当一覧全体を上書きする場合は `--team`（複数可）を渡す。

短い要件や設計案は `--requirements` / `--design` で直接渡し、長文は標準入力（`--requirements-file -` または `--design-file -` のどちらか一方のみ）や既存の設計書ファイル（`--*-file <ファイル>`）と組み合わせれば、`exec --prepare-only` で実行フォルダ作成と入力固定を 1 コマンドで行える（2 ファイルを新規編集する場合は下の段階実行を使う）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" exec --product claude-code review-plan <slug> --requirements '<要件>' --design '<設計案>' --root-model <Rootのモデル名> [--team <担当>] [--cd <dir>] [--reference <参照ファイル>] --prepare-only
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" exec --product claude-code review-plan <slug> --requirements-file - --design-file <設計書ファイル> --root-model <Rootのモデル名> [--team <担当>] [--cd <dir>] [--reference <参照ファイル>] --prepare-only
```

段階実行の場合は、`new-run` が出力した実行フォルダの `requirements.md` に要件と制約、`design.md` に設計案・根拠・未確認の前提を書いてから `prepare` を実行する。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" new-run --product claude-code review-plan <slug> --root-model <Rootのモデル名> [--team <担当>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>]
```

コマンド出力または `run.json` で共有範囲と担当を確認し、[起動・記録と再レビュー](references/review-workflow.md)・[担当と経路](references/reviewers.md) に沿って自社担当（Agent）と外部 CLI 担当を同じターンで並列起動する（一部担当の失敗時は `exec` を再実行せず同じ `<実行フォルダ>` に `run` を使う）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" run <実行フォルダ> [--only <担当>] --effort "${CLAUDE_EFFORT}" [--timeout <秒>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" record <実行フォルダ> <自社担当> --effort "${CLAUDE_EFFORT}"
```
