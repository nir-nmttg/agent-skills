---
name: architecture-alignment-review
description: "構造上の判断を含む変更で、配置・責務・依存の向きが既存設計に沿うか独立して確認する。"
---

# 差分と既存設計の整合を確かめる

明示的に頼まれたとき、または処理の配置、責務、依存、共通化の判断が必要な変更で使う。実装作業では関連する確認の後、`implementation-review` を行う場合はその前に実施する。

1. 対象差分、既存の設計方針、意図した例外を整理する。
2. 独立したレビュアーに、既存の設計を基準に差分を比較してもらう。
3. 明文化された規則と実装上の慣習を区別し、比較対象と根拠を確かめて採否を決める。共通の採否・再レビュー基準は [レビュー指摘の採否](references/review-judgment.md) と [再レビューの要否と範囲](references/review-followup.md) に従う。

## Codex で実行する

未設定時の担当は Sol。`$omni-review-config` で差分用の担当を保存してあれば、その組み合わせで実行する。

```bash
python3 -I -S -B <review.py> prepare architecture-alignment-review <入力ファイル> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted]
```

実行前に `prompt.md` と `review.json` の担当を確認し、[起動・記録の手順](references/run.md) で自社担当（サブエージェント）と外部 CLI 担当を並列起動する。外部 CLI 担当には次を使う。

```bash
python3 -I -S -B <review.py> run <実行フォルダ> --only <外部担当> [--effort <level>]
```

自社サブエージェントの返答は `<実行フォルダ>/<担当>/answer.md` に保存し、`record` で完了を記録する。

```bash
python3 -I -S -B <review.py> record <実行フォルダ> <自社担当> [--effort <level>]
```
