---
name: review-plan
description: "複数の選択肢や前提判断を含む設計案・実装計画を提示または実装する前に必ず起動し、独立レビューで要件と根拠を確かめる。"
argument-hint: "[--team <担当> ...] [--cd <dir>] [設計書のパス] [補足]"
allowed-tools: "Bash(python3 -I -S -B *review-plan/scripts/review.py*), Read, Grep, Glob, Write(//**/artifacts/review-plan/claude-code/**), Edit(//**/artifacts/review-plan/claude-code/**)"
---

# 設計や実装計画をレビューする

レビューを明示的に頼まれたとき、または実装方法・データ・移行などの選択を含む案を提示・実装する前に使う。一通りの方針しかない変更や、ユーザーがレビュー不要とした場合は自動では起動しない。

1. 指定された設計書か会話中の最新案を対象にし、要件、利用前提（内部限定か公開か等）、今回やらないこと（非スコープ）、決定済みの事項を `requirements.md` にそろえる。案がなければ対象を確認する。探索で確認した実在する変更予定・根拠ファイルがある場合は、既存の `--reference` で渡して各担当の重複探索を抑える。
2. 独立したレビュアーに同じ固定入力を渡し、判断の理由と前提を確かめてもらう。担当は `configure-reviews` の設計用設定（通常は `Opus`・`Sol`・`Neon`）に従い、全担当に Root の推論レベルと `--root-model <Rootのモデル名>` を渡す。現在の Root が上位モデル（`Fable`・`Astra`・`Carbon`）のときは、保存済みの設計用担当の各社を自動で上位モデル（`fable`・`astra`・`carbon`）に切り替えて実行する（未設定の他社は追加しない。担当一覧全体を単発で上書きする場合は `--team` を使い、同社の通常・上位モデルは同時指定しない）。
3. 要件ごとの意見が食い違う場合は、該当箇所と根拠を照らして判断する。採否は [レビュー指摘の採否](references/review-judgment.md)、再レビューは [再レビューの要否と範囲](references/review-followup.md) に従う（複数参照ファイルを読む場合は同一ターンで並列読取する）。
4. 計画を作成中なら採用した指摘を案に反映する。レビューだけの依頼では原文を保ち、指摘と変更案を返す。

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
