+++
name = "review-changes"
description = "動作・テスト・指示・文書の意味を変える Git 差分があるとき、完了報告・コミット・PR の前に必ず起動し、独立レビューで不具合や回帰を確かめる。"
invocation = "auto"
references = ["review-judgment.md", "review-followup.md"]
shared_scripts = ["git_state.py", "safe_env.py", "agy_client.py", "review_config.py", "review_providers.py", "review_diff.py", "review.py"]
host_commands = ["scripts/review.py"]
+++

# 実装の差分をレビューする

動作、テスト、スキル指示、文書の意味が変わり、差分から不具合・回帰・要件漏れを見つけられるときに使う。差分に判断材料がない場合、意味を変えない修正、Git 管理外の対象、またはユーザーが省くよう頼んだ場合は自動起動を省く。

実装作業では必要なテスト・画面確認・設計適合レビューの後、完了報告・コミット・PR の前に行う。

1. 要件、受け入れ条件、既存契約、利用前提（呼び出し元の範囲等）と非スコープを `requirements.md` にまとめ、差分の範囲を確定して独立したレビュアーに同じ固定入力を渡す。担当は `configure-reviews` の実装用設定に従い、全担当に Root の推論レベルを渡す。
2. 要件との食い違いと指摘が起きる条件・影響を対象コードで調べる。採否は [レビュー指摘の採否](references/review-judgment.md) に従い、判断と必要な追試を記録する。予定した担当のうち結果を返さない担当があれば未確認として報告し、委任実装を含む変更では完了を保留する。
3. 採用した指摘を直したら影響範囲を確かめる。再レビューの要否・範囲・上限は [再レビューの要否と範囲](references/review-followup.md) を使う。

{{execution}}
