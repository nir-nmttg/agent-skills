---
name: review-architecture
description: "配置・責務・依存・共通化など構造上の判断を含む変更で、テスト後・実装レビュー前に必ず起動し、既存設計との整合を独立確認する。"
---

# 差分と既存設計の整合を確かめる

明示的に頼まれたとき、または処理の配置、責務、依存、共通化の判断が必要な変更で使う。実装作業では関連する確認の後、`review-changes` を行う場合はその前に実施する。同じ観点を一括整備で確認済みなら、その結果を再利用できる。

1. 対象差分、既存の設計方針、依頼の要点・利用前提・非スコープ、決定済みの制約と意図した例外を整理し、`constraints.md` にまとめる。
2. 独立したレビュアーに同じ固定入力を渡し、既存の設計を基準に差分を比較してもらう。担当は `configure-reviews` の設計適合用設定に従い、全担当に Root の推論レベルを渡す。
3. 明文化された規則と実装上の慣習を区別し、比較対象と根拠を確かめて採否を決める。共通の採否・再レビュー基準は [レビュー指摘の採否](references/review-judgment.md) と [再レビューの要否と範囲](references/review-followup.md) に従う。

## Antigravity での実行

未設定時の担当は Hydrogen。`/configure-reviews` で設計適合用担当を保存していればその組み合わせを使う。その回だけ担当を指定する場合は `--team`（複数可）を渡す。

共有範囲（`--base` / `--commit` / `--path` 等）を明示して事前に確定できる通常レビューでは、短い制約は `--constraints '<制約>'` で直接渡して一時ファイル作成を省き、長文や複数入力はサンドボックス内の対象 checkout 外の一時ファイル（`/tmp` 等）へ用意して `--constraints-file <制約ファイル>` を使い、`exec` で作成・固定・並列実行を 1 コマンドで行える。範囲オプションを省略する場合や固定資料を確認してから外部送信したい場合は `--prepare-only` を付けるか、`new-run`・`prepare`・`run` を段階実行する。

```bash
agent-skills review exec review-architecture <slug> --constraints '<制約>' [--team <担当>] [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>] [--prepare-only]
agent-skills review exec review-architecture <slug> --constraints-file <制約ファイル> [--team <担当>] [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>] [--prepare-only]
```

段階実行・再試行・再レビューには次を使う（段階実行時は `new-run` のあとに実行フォルダの `constraints.md` へ制約を記入してから `prepare` する。一部担当の失敗時は `exec` を再実行せず同じ `<実行フォルダ>` に `run` を使う）。

```bash
agent-skills review new-run review-architecture <slug> [--team <担当>]
agent-skills review prepare <実行フォルダ> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>]
agent-skills review run <実行フォルダ> [--only <担当>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>]
agent-skills review record <実行フォルダ> root --effort <Rootの推論レベル> --model <Rootのモデル名>
```

共有範囲はコマンド出力または `run.json` で確認する。全担当に Root の推論レベルと `--root-model <Rootのモデル名>` を渡す（修正箇所の再レビューは `followup-reviewer` で実行し `record` で記録する）。[起動・記録と再レビュー](references/review-workflow.md)・[担当と経路](references/reviewers.md) を参照する。

以下はネットワーク・認証・ホーム配下の設定・Git 一時領域へのアクセスが必要なため、サンドボックス外（ホスト）で実行する: `agent-skills review`
