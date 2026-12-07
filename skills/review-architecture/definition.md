+++
name = "review-architecture"
description = "配置・責務・依存・共通化など構造上の判断を含む変更で、テスト後・実装レビュー前に必ず起動し、既存設計との整合を独立確認する。"
invocation = "auto"
references = ["review-judgment.md", "review-followup.md"]
shared_scripts = ["git_state.py", "safe_env.py", "agy_client.py", "review_config.py", "review_providers.py", "review_diff.py", "review.py"]
host_commands = ["scripts/review.py"]
+++

# 差分と既存設計の整合を確かめる

明示的に頼まれたとき、または処理の配置、責務、依存、共通化の判断が必要な変更で使う。実装作業では関連する確認の後、`review-changes` を行う場合はその前に実施する。同じ観点を一括整備で確認済みなら、その結果を再利用できる。

1. 対象差分、既存の設計方針、依頼の要点・利用前提・非スコープ、決定済みの制約と意図した例外を整理し、`constraints.md` にまとめる。
2. 独立したレビュアーに同じ固定入力を渡し、既存の設計を基準に差分を比較してもらう。担当は `configure-reviews` の設計適合用設定に従い、全担当に Root の推論レベルを渡す。
3. 明文化された規則と実装上の慣習を区別し、比較対象と根拠を確かめて採否を決める。共通の採否・再レビュー基準は [レビュー指摘の採否](references/review-judgment.md) と [再レビューの要否と範囲](references/review-followup.md) に従う。

{{execution}}
