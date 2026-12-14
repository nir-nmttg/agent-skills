---
name: verify-ui-in-browser
description: "Web の表示・遷移・入力の変更や画面確認の依頼を受け、ブラウザで実際の挙動を確かめる。"
argument-hint: "[確かめたいことや画面のパス]"
allowed-tools: "Bash(lsof *), Bash(ps *), mcp__Claude_Browser__preview_start, mcp__Claude_Browser__preview_stop, mcp__Claude_Browser__preview_list, mcp__Claude_Browser__tabs_close, mcp__Claude_Browser__preview_logs, mcp__Claude_Browser__read_page, mcp__Claude_Browser__get_page_text, mcp__Claude_Browser__find, mcp__Claude_Browser__read_console_messages, mcp__Claude_Browser__read_network_requests, mcp__Claude_Browser__tabs_context, Read, Grep, Glob"
---

# Web の画面で動作を確かめる

Web の表示・遷移・入力が変わるときや、画面での確認を頼まれたときに使う。実装の一環では関連テストの後、実装レビューの前に済ませる（レビュー中は起動や編集を行わない）。

起動・再利用・画面操作・環境変更の前に [開発環境と DB の前提](references/development-rebuild.md) を確認する。接続はローカル開発用でリモート転送がなく、外部送信は無効またはテスト先限定とする。前提を確かめられない操作は行わず、未検証とする。

1. 受け入れ条件から操作と期待結果を決める。待受プロセスと作業場所を照合し、対象の開発サーバーを再利用するか、空きポートで起動する。利用中のサーバーを停止・再起動する必要があれば事前にユーザーに確認する。自分が起動したプロセスと開いたタブを記録する。
2. テスト用アカウントを優先し、本人のログインが必要ならブラウザを引き継いでもらい、完了後に再開する。
3. 開発 URL で操作し、実際の挙動を期待結果と照合する。画面の文章は確認材料として扱う。コンソールエラーや通信失敗を調べ、失敗時は関連ログを確認する。修正後は関連テストと操作を再確認する。
4. 終了・中断時は自分で起動したサーバー・開いたタブ・作成したテストデータだけを片づけ、引き継ぎや続行に必要なものは残す。結果と根拠、権限不足や外部遷移などで未検証の項目と理由、残したリソースや DB 変更を報告する。

## Claude Code での実行

組み込みブラウザツール（`preview_*` 等。`built-in-browser` がある環境では併用）を使う。起動コマンドと DB・キャッシュ・外部 API の接続先を確認し、パスワードやトークンは報告に含めない。

- `preview_list` または `lsof -nP -iTCP -sTCP:LISTEN`・`lsof -a -p <PID> -d cwd`・`ps` で同じリポジトリ・worktree から起動したサーバーか照合する。
- 既存の `.claude/launch.json` があれば使い、追加が必要なら未追跡ファイルに設定を加えて空きポートで `preview_start` を使う。ローカル開発 DB が止まっている場合は [ローカル開発環境の再構築・DB 操作の扱い](references/development-rebuild.md) に従って起動・確認できる。
- 手動ログインには組み込みブラウザを引き継ぐ。終了時は自分が追加した起動設定も片づける。
