+++
name = "skills-preflight"
description = "エージェント用スキルの定義・リンクと必要な実行環境を確認し、利用可否と不足への対処を示す。"
invocation = "manual"
shared_scripts = ["repo-root.sh", "dist-common.sh", "omni_review.py", "review_providers.py"]
host_commands = ["scripts/check.sh"]
+++

# スキルを使う準備を確認する

確認対象のスキル定義、設定、リンク、参照する補助ファイル、必要なコマンド・バージョン・認証を調べる。本処理そのものは起動しない。

1. 対象エージェントの確認スクリプトを実行し、スキルの宣言と参照先を照合する。
2. 利用可能なコマンド、モデル・サブエージェント、ログイン状態、必要な権限を確認する。秘密値は表示しない。
3. スキルごとに「使える・条件付き・使えない・未確認」を根拠とともに示し、不足の影響と対処を案内する。ログイン不足と権限不足は区別する。

{{execution}}
