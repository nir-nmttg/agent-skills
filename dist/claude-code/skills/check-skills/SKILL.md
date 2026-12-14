---
name: check-skills
description: "Claude Code 用スキルのコマンド・ログイン・リンクを確認し、利用可否と不足への対処を案内する。"
disable-model-invocation: true
allowed-tools: "Bash(bash *check-skills/scripts/check.sh*)"
---

# スキルを使う準備を確認する

対象エージェントの確認スクリプトを実行し、出力からスキルごとの利用可否（使える・条件付き・使えない・未確認）と不足への対処を根拠とともに案内する。本処理の起動やインストール・リンク・ログイン自体は実行せず、秘密値は表示しない。ログイン不足と権限不足は区別する。

## Claude Code での実行

導入状態の確認結果は shell expansion でスキル使用前に表示する。設定やリンクは変更しない。`agy models` の照会時にモデル一覧のキャッシュを更新する場合がある。

!`bash "${CLAUDE_SKILL_DIR}/scripts/check.sh" 2>&1`

出力が空またはエラーなら `bash "${CLAUDE_SKILL_DIR}/scripts/check.sh"` を直接実行して再取得する。このスキル自体はインストール・リンク・ログインを実行せず、不足している項目と対処コマンドを案内する。サブエージェントを初めてリンクした場合は新しいセッションが必要なことを伝える。
