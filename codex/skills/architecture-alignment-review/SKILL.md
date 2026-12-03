---
name: architecture-alignment-review
description: 差分の配置・責務・依存の向き・共通処理が既存設計に沿っているか Sol と Terra に独立して確認させる。構造上の判断を含む変更のテスト後に使う。
---

# 差分と既存設計の整合を確かめる

明示依頼があるとき、または既存設計に沿うか判断が必要な変更で使う。実装作業の一環では関連するテストの後に行い、`implementation-review` も使う場合はその前に済ませる。

1. 差分の範囲、既存の設計方針、意図した例外をまとめる。
2. [共通手順](../implementation-review/references/run.md) に従い、`architecture-alignment-review` として Sol と Terra に渡す。
3. 規則と慣習を区別し、比較対象と根拠を確かめて採否を決める。
