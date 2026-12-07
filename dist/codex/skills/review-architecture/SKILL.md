---
name: review-architecture
description: "配置・責務・依存・共通化など構造上の判断を含む変更で、テスト後・実装レビュー前に必ず起動し、既存設計との整合を独立確認する。"
---

# 差分と既存設計の整合を確かめる

明示的に頼まれたとき、または処理の配置、責務、依存、共通化の判断が必要な変更で使う。実装作業では関連する確認の後、`review-changes` を行う場合はその前に実施する。同じ観点を一括整備で確認済みなら、その結果を再利用できる。

1. 対象差分、既存の設計方針、依頼の要点・利用前提・非スコープ、決定済みの制約と意図した例外を整理し、`constraints.md` にまとめる。
2. 独立したレビュアーに同じ固定入力を渡し、既存の設計を基準に差分を比較してもらう。担当は `configure-reviews` の設計適合用設定に従い、全担当に Root の推論レベルを渡す。
3. 明文化された規則と実装上の慣習を区別し、比較対象と根拠を確かめて採否を決める。共通の採否・再レビュー基準は [レビュー指摘の採否](references/review-judgment.md) と [再レビューの要否と範囲](references/review-followup.md) に従う。

## Codex での実行

未設定時の担当は Sol。`$configure-reviews` で設計適合用担当を保存していればその組み合わせを使う。その回だけ担当を指定する場合は `--team`（複数可）を渡す。

短い制約は `--constraints '<制約>'` で直接渡して一時ファイル作成を省き、長文や複数入力はサンドボックス内の対象 checkout 外の一時ファイル（`/tmp` 等）へ用意して `--constraints-file <制約ファイル>` を使うと、`exec --prepare-only` で実行フォルダ作成と入力固定を 1 コマンドで行える（段階的に行う場合は `new-run`・`prepare` を使う）。

```bash
agent-skills review exec review-architecture <slug> --constraints '<制約>' [--team <担当>] [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>] --prepare-only
agent-skills review exec review-architecture <slug> --constraints-file <制約ファイル> [--team <担当>] [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>] --prepare-only
```

段階実行の場合は、`new-run` が出力した実行フォルダの `constraints.md` に制約を書いてから `prepare` を実行する。

```bash
agent-skills review new-run review-architecture <slug> [--team <担当>]
agent-skills review prepare <実行フォルダ> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>]
```

コマンド出力または `run.json` で共有範囲と担当を確認し、[起動・記録と再レビュー](references/review-workflow.md)・[担当と経路](references/reviewers.md) に沿って自社担当（サブエージェント）と外部 CLI 担当を同じターンで並列起動する（一部担当の失敗時は `exec` を再実行せず同じ `<実行フォルダ>` に `run` を使う）。

```bash
agent-skills review run <実行フォルダ> [--only <担当>] [--effort <level>]
agent-skills review record <実行フォルダ> <自社担当> [--effort <level>]
```

以下はネットワーク・認証・ホーム配下の設定・Git 一時領域へのアクセスが必要なため、サンドボックス外（ホスト）で実行する: `agent-skills review`
