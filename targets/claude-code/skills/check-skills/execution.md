## Claude Code での実行

導入状態の確認結果は shell expansion でスキル使用前に表示する。設定やリンクは変更しない。`agy models` の照会時にモデル一覧のキャッシュを更新する場合がある。

!`bash "${CLAUDE_SKILL_DIR}/scripts/check.sh" 2>&1`

出力が空またはエラーなら `bash "${CLAUDE_SKILL_DIR}/scripts/check.sh"` を直接実行して再取得する。このスキル自体はインストール・リンク・ログインを実行せず、不足している項目と対処コマンドを案内する。サブエージェントを初めてリンクした場合は新しいセッションが必要なことを伝える。
