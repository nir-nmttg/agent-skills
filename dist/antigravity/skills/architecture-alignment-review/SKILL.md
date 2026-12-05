---
name: architecture-alignment-review
description: "構造上の判断を含む変更で、配置・責務・依存の向きが既存設計に沿うか独立して確認する。"
---

# 差分と既存設計の整合を確かめる

明示的に頼まれたとき、または処理の配置、責務、依存、共通化の判断が必要な変更で使う。実装作業では関連する確認の後、`implementation-review` を行う場合はその前に実施する。

1. 対象差分、既存の設計方針、意図した例外を整理する。
2. 独立したレビュアーに、既存の設計を基準に差分を比較してもらう。
3. 明文化された規則と実装上の慣習を区別し、比較対象と根拠を確かめて採否を決める。共通の採否・再レビュー基準は [レビュー指摘の採否](references/review-judgment.md) と [再レビューの要否と範囲](references/review-followup.md) に従う。

## Antigravity で実行する

担当は保存した組み合わせを使う。未設定時は Neon が担当する。

```bash
python3 -I -S -B <review.py> new-run architecture-alignment-review <slug>
```

配置・責務・依存について決定済みの制約を `constraints.md` に書く。既存の設計と比較するためのコードや文書を `--reference` で添える。

```bash
python3 -I -S -B <review.py> prepare <実行フォルダ> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--reference <参照ファイル>]
python3 -I -S -B <review.py> run <実行フォルダ> [--only <担当>] --effort <Rootの推論レベル>
```

`run` の前に、選んだ担当へ共有する範囲を `prompt.md` で確認する。全担当に Root の推論レベルを渡す（モデルの上限を超える場合はそのモデルの上限で実行される）。[実行結果と再レビュー](references/workflow.md)・[担当と認証](references/reviewers.md) を参照する。
