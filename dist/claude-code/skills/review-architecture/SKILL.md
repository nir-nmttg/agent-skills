---
name: review-architecture
description: "配置・責務・依存・共通化など構造上の判断を含む変更で、テスト後・実装レビュー前に必ず起動し、既存設計との整合を独立確認する。"
argument-hint: "[--team <担当> ...] [--base <ref> | --commit <sha> | --uncommitted] [補足]"
allowed-tools: "Bash(python3 -I -S -B *review-architecture/scripts/review.py*), Read, Grep, Glob, Write(//**/artifacts/review-architecture/claude-code/**), Edit(//**/artifacts/review-architecture/claude-code/**)"
---

# 差分と既存設計の整合を確かめる

明示的に頼まれたとき、または処理の配置、責務、依存、共通化の判断が必要な変更で使う。実装作業では関連する確認の後、`review-changes` を行う場合はその前に実施する。同じ観点を一括整備で確認済みなら、その結果を再利用できる。

1. 対象差分、既存の設計方針、依頼の要点・利用前提・非スコープ、決定済みの制約と意図した例外を整理し、`constraints.md` にまとめる。
2. 独立したレビュアーに同じ固定入力を渡し、既存の設計を基準に差分を比較してもらう。担当は `configure-reviews` の設計適合用設定に従い、全担当に Root の推論レベルを渡す。
3. 明文化された規則と実装上の慣習を区別し、比較対象と根拠を確かめて採否を決める。共通の採否・再レビュー基準は [レビュー指摘の採否](references/review-judgment.md) と [再レビューの要否と範囲](references/review-followup.md) に従う。

## Claude Code での実行

未設定時の担当は Sonnet。`/configure-reviews` で設計適合用担当を保存していればその組み合わせを使う。その回だけ担当を指定する場合は `--team`（複数可）を渡す。

決定済みの配置・責務・依存の制約を標準入力（`--constraints-file -`）や `--constraints` で渡せば、`exec --prepare-only` で実行フォルダ作成と入力固定を 1 コマンドで行える（長文の制約ファイルを編集して渡す場合は下の段階実行を使う）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" exec --product claude-code review-architecture <slug> --constraints-file - [--team <担当>] [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>] --prepare-only
```

段階実行の場合は、`new-run` が出力した実行フォルダの `constraints.md` に制約を書いてから `prepare` を実行する。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" new-run --product claude-code review-architecture <slug> [--team <担当>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" prepare <実行フォルダ> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>]
```

コマンド出力または `run.json` で共有範囲と担当を確認し、[起動・記録と再レビュー](references/review-workflow.md)・[担当と経路](references/reviewers.md) に沿って自社担当（Agent）と外部 CLI 担当を同じターンで並列起動する（一部担当の失敗時は `exec` を再実行せず同じ `<実行フォルダ>` に `run` を使う）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" run <実行フォルダ> [--only <担当>] --effort "${CLAUDE_EFFORT}"
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" record <実行フォルダ> <自社担当> --effort "${CLAUDE_EFFORT}"
```
