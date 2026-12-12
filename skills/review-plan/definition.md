+++
name = "review-plan"
description = "選択肢・前提・データ構造・移行の判断を伴う設計案を、提示・実装前に独立レビューする。"
invocation = "auto"
references = ["review-judgment.md", "review-followup.md"]
shared_scripts = ["git_state.py", "safe_env.py", "agy_client.py", "review_config.py", "review_providers.py", "review_diff.py", "review.py"]
host_commands = ["scripts/review.py"]
+++

# 設計や実装計画をレビューする

レビューを明示的に頼まれたとき、または実装方法・データ・移行などの選択を含む案を提示・実装する前に使う。一通りの方針しかない変更や、ユーザーがレビュー不要とした場合は自動では起動しない。

1. 指定された設計書か会話中の最新案を対象にし、要件、利用前提（内部限定か公開か等）、今回やらないこと（非スコープ）、決定済みの事項を `requirements.md` にそろえる。案がなければ対象を確認する。探索で確認した実在する変更予定・根拠ファイルがある場合は、既存の `--reference` で渡して各担当の重複探索を抑える。
2. 独立したレビュアーに同じ固定入力を渡し、判断の理由と前提を確かめてもらう。担当は `configure-reviews` の設計用設定に従い、全担当に Root の推論レベルを渡す。
3. 要件ごとの意見が食い違う場合は、該当箇所と根拠を照らして判断する。採否は [レビュー指摘の採否](references/review-judgment.md)、再レビューは [再レビューの要否と範囲](references/review-followup.md) に従う。
4. 計画の作成依頼なら採用した指摘を案に反映し、レビューのみの依頼なら原案を保って指摘と修正案を返す。レビュー後の実装方法と次の作業は Root が要件・範囲・確認方法に基づいて判断する。

{{execution}}
