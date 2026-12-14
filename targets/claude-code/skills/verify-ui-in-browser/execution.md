## Claude Code での実行

組み込みブラウザツール（`preview_*` 等。`built-in-browser` がある環境では併用）を使う。起動コマンドと DB・キャッシュ・外部 API の接続先を確認し、パスワードやトークンは報告に含めない。

- `preview_list` または `lsof -nP -iTCP -sTCP:LISTEN`・`lsof -a -p <PID> -d cwd`・`ps` で同じリポジトリ・worktree から起動したサーバーか照合する。
- 既存の `.claude/launch.json` があれば使い、追加が必要なら未追跡ファイルに設定を加えて空きポートで `preview_start` を使う。ローカル開発 DB が止まっている場合は [ローカル開発環境の再構築・DB 操作の扱い](references/development-rebuild.md) に従って起動・確認できる。
- 手動ログインには組み込みブラウザを引き継ぐ。終了時は自分が追加した起動設定も片づける。
