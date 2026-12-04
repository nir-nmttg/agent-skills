---
name: architecture-alignment-review
description: "配置・責務・依存の向きを Neon・Opus・Sol が独立して確認する。"
---

# 差分と既存設計の整合を確かめる

明示的に頼まれたとき、または処理の配置、責務、依存、共通化の判断が必要な変更で使う。実装作業では関連する確認の後、`implementation-review` を行う場合はその前に実施する。

1. 対象差分、既存の設計方針、意図した例外を整理する。
2. 独立したレビュアーに、既存の設計を基準に差分を比較してもらう。
3. 明文化された規則と実装上の慣習を区別し、比較対象と根拠を確かめて採否を決める。共通の採否・再レビュー基準は [レビュー指摘の採否](references/review-judgment.md) と [再レビューの要否と範囲](references/review-followup.md) に従う。

## Antigravity で実行する

実行フォルダを作り、`constraints.md` にユーザーが決めた配置・責務・依存の制約を書きます。`prepare` は差分と変更後のテキストファイルを固定入力へ含めます。

```bash
python3 -I -S -B <review.py> new-run architecture-alignment-review <slug>
python3 -I -S -B <review.py> prepare <実行フォルダ> [--cd <checkout>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--reference <参照ファイル>]
python3 -I -S -B <review.py> run <実行フォルダ> [--only neon|opus|sol] --effort <現在の Root の推論レベル>
```

構造上の判断がない場合、または同じ観点をすでに確認済みの場合は起動を省きます。既存の責務や依存と比較するコード・設計文書を `--reference` で渡し、実行前に `prompt.md` 内で根拠を読めることを確認してください。比較対象がない場合は未確認の範囲を記録します。レビュー中は対象 checkout を変更しないでください。

担当、利用条件、同一入力・権限の扱いは `references/workflow.md` と `references/reviewers.md` に従います。
