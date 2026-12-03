---
name: architecture-alignment-review
description: "差分の配置・責務・依存の向き・共通処理が既存設計に沿っているか Sol と Terra に独立して確認させる。構造上の判断を含む変更のテスト後に使う。"
---

# 差分と既存設計の整合を確かめる

明示的に頼まれたとき、または処理の配置、責務、依存、共通化の判断が必要な変更で使う。実装作業では関連する確認の後、`implementation-review` を行う場合はその前に実施する。

1. 対象差分、既存の設計方針、意図した例外を整理する。
2. 独立したレビュアーに、既存の設計を基準に差分を比較してもらう。
3. 明文化された規則と実装上の慣習を区別し、比較対象と根拠を確かめて採否を決める。共通の採否・再レビュー基準は [レビュー指摘の採否](references/review-judgment.md) と [再レビューの要否と範囲](references/review-followup.md) に従う。

## Codex の実行先と差分指定

`references/run.md` の run 手順に従い、レビュー名 `architecture-alignment-review`、担当 Sol と Terra で起動する。差分の比較範囲は runner の `prepare` に次のいずれかで渡す。

```text
--base <ref> | --commit <sha> | --uncommitted
```
