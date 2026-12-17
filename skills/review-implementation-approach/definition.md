+++
name = "review-implementation-approach"
description = "実装方法・データ構造・移行などの設計判断と前提を、提案・実装前に独立レビューする。"
invocation = "auto"
references = ["review-judgment.md", "review-followup.md"]
shared_scripts = ["git_state.py", "safe_env.py", "agy_client.py", "review_config.py", "review_providers.py", "review_diff.py", "review_engine.py", "review.py"]
host_commands = ["scripts/review.py"]
+++

# 実装方針をレビューする

設計レビューの依頼を受けたときや、設計判断を伴う案を提示・実装する前に使う。方針が一通りの場合やレビュー不要の指定がある場合は自動起動しない。

1. 指定の設計書か会話中の最新案を使う。計画・実装の依頼で案がなければ、調査をもとに方針と根拠をまとめる。レビューだけの依頼で対象が不明なら確認する。
2. 要件・利用前提・対象外・決定事項を `requirements.md`、案と根拠を `design.md` にまとめる。根拠となる checkout 内のファイルは `--reference` で添え、全担当に同じ資料と Root の推論レベルを渡す。
3. 要件と根拠を照合して [指摘の採否](references/review-judgment.md) と [再レビューの要否](references/review-followup.md) を判断する。
4. 採用した指摘を反映し、依頼に応じて案を提示するか実装に進む。レビューだけの依頼では原案を保ち、指摘と修正案を返す。

{{execution}}
