+++
name = "review-code-changes"
description = "動作・テスト・指示・文書の意味や、配置・責務・依存関係を変える Git 差分を、完了報告・コミット・PR 前に独立レビューする。"
invocation = "auto"
references = ["review-judgment.md", "review-followup.md"]
shared_scripts = ["git_state.py", "safe_env.py", "agy_client.py", "review_config.py", "review_providers.py", "review_diff.py", "review_engine.py", "review.py"]
host_commands = ["scripts/review.py"]
+++

# 実装の差分をレビューする

動作・テスト・指示・文書の意味やコードの構造が変わり、Git 差分から不具合・回帰・要件漏れ・設計の不整合を判断できるときに使う。表記・整形だけの変更やレビュー不要の指定がある場合は自動起動しない。

実装時は必要なテスト・画面確認の後、完了報告・コミット・PR の前に行う。要件・範囲・差分が同じなら、再確認の依頼がない限り完了済みの結果を使う。

1. 要件・受け入れ条件・既存契約・利用前提・対象外を `requirements.md` にまとめる。構造変更や MAGI の合議を経た実装では、採用した方針・制約・意図した例外と、権限・データ損失・復旧に関する懸念も含める。
2. 比較範囲を決め、契約変更なら主要な呼び出し元、構造変更なら同じ層の既存実装を checkout 内から 1〜2 件 `--reference` で添える。全担当に同じ差分・資料と Root の推論レベルを渡す。
3. 発生条件と影響をコードで確かめ、明文化された規則と慣習を区別して [指摘の採否](references/review-judgment.md) と必要な追試を記録する。結果が揃わない場合は未確認の担当を報告し、委任実装を含む変更では完了を保留する。
4. レビューだけの依頼では指摘と修正案を返す。修正も依頼範囲に含む場合は、採用した指摘を反映して影響範囲を確かめる。再確認には [再レビューの要否と範囲](references/review-followup.md) を使う。

{{execution}}
