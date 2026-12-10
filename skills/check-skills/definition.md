+++
name = "check-skills"
description = "エージェント用スキルの定義・リンクと必要な実行環境を確認し、利用可否と不足への対処を示す。"
invocation = "manual"
shared_scripts = ["safe_env.py", "dist_catalog.py", "agy_client.py", "review_config.py", "review_providers.py", "check_skills.py"]
+++

# スキルを使う準備を確認する

対象エージェントの確認スクリプトを実行し、出力からスキルごとの利用可否（使える・条件付き・使えない・未確認）と不足への対処を根拠とともに案内する。本処理の起動やインストール・リンク・ログイン自体は実行せず、秘密値は表示しない。ログイン不足と権限不足は区別する。

{{execution}}
