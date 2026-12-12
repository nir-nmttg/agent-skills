+++
name = "review-changes"
description = "動作・テスト・指示・文書の意味や、配置・責務・依存関係を変える Git 差分を、完了報告・コミット・PR 前に独立レビューする。"
invocation = "auto"
references = ["review-judgment.md", "review-followup.md"]
shared_scripts = ["git_state.py", "safe_env.py", "agy_client.py", "review_config.py", "review_providers.py", "review_diff.py", "review.py"]
host_commands = ["scripts/review.py"]
+++

# 実装の差分をレビューする

動作、テスト、スキル指示、文書の意味を変える差分、または配置・責務・依存・共通化など構造上の判断を含む差分があり、差分から不具合・回帰・要件漏れ・設計不整合を見つけられるときに使う（両方該当する場合も起動は 1 回）。差分に判断材料がない場合、表記や整形のみで動作・構造・意味を変えない修正、Git 管理外の対象、またはユーザーが省くよう頼んだ場合は自動起動を省く。

実装作業では必要なテスト・画面確認の後、完了報告・コミット・PR の前に行う。

同じ範囲・同じ差分のレビューが完了し、要件にも変更がない場合は、完了報告・コミット・PR のために重ねて実行しない。明示された再レビューや修正後の再確認は [再レビューの要否と範囲](references/review-followup.md) に従う。

1. 要件、受け入れ条件、既存契約、利用前提（呼び出し元の範囲等）と非スコープを `requirements.md` にまとめ、差分の範囲を確定して独立したレビュアーに同じ固定入力を渡す。構造判断を含む変更や `review-plan` を経た実装では、確定した設計方針・決定済みの制約・意図した例外も `requirements.md` に含める（checkout 外の設計書は `--reference` に渡さず、再レビューにも自動継承させる）。checkout 内の比較対象として、契約変更時は主要な呼び出し元、構造判断時は同層の既存実装を 1〜2 件 `--reference` で渡す。担当は `configure-reviews` の実装用設定に従い、全担当に Root の推論レベルを渡す。
2. 要件との食い違い、指摘が起きる条件・影響、明文化された規則と実装上の慣習の区別を対象コードで調べる。採否は [レビュー指摘の採否](references/review-judgment.md) に従い、判断と必要な追試を記録する。予定した担当のうち結果を返さない担当があれば未確認として報告し、委任実装を含む変更では完了を保留する。
3. 採用した指摘を直したら影響範囲を確かめる。再レビューの要否・範囲・上限は [再レビューの要否と範囲](references/review-followup.md) を使う。

{{execution}}
