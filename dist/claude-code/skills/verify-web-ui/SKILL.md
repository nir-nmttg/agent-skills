---
name: verify-web-ui
description: "Web の表示・遷移・入力が変わる変更で、テスト後・実装レビュー前に必ず起動し、開発環境で組み込みブラウザを操作して挙動を確かめる。"
argument-hint: "[確かめたいことや画面のパス]"
allowed-tools: "Bash(lsof *), Bash(ps *), mcp__Claude_Browser__preview_start, mcp__Claude_Browser__preview_stop, mcp__Claude_Browser__preview_list, mcp__Claude_Browser__tabs_close, mcp__Claude_Browser__preview_logs, mcp__Claude_Browser__read_page, mcp__Claude_Browser__get_page_text, mcp__Claude_Browser__find, mcp__Claude_Browser__read_console_messages, mcp__Claude_Browser__read_network_requests, mcp__Claude_Browser__tabs_context, Read, Grep, Glob"
---

# Web の画面で動作を確かめる

Web の表示・遷移・入力が変わるときや、画面での確認を頼まれたときに使う。実装の一環では関連するテストと必要な設計適合確認の後に行い、実装レビューを使う場合はその前に済ませる。実装レビュー中は画面確認のための起動や編集を待つ。

受け入れ条件から操作と期待結果を決める。起動や操作の前に、接続先が開発・テスト用で、メール・決済・Webhook などの外部送信が無効かテスト先に限られると確かめる。接続先が不明、DB リセット・テーブル削除、トンネルやリモート接続を伴う場合は起動・操作せず未検証とする。コンテナの起動・再作成を伴う確認、起動時の DB 変更、テストデータの作成・更新、ログインは [開発 DB とテストデータを扱う](references/development-data.md)・[起動時のマイグレーションの条件](references/development-migrations.md)・[環境を作り直す場合の案](references/development-rebuild.md) に従い、条件や必要な了承を確認できない操作は行わない。

1. 実行環境ごとの手順で対象コードに対応した開発・テスト環境を用意する。待受プロセスと作業場所を照合し、二重起動やユーザーが使っているリソースの停止を避け、自分が起動したプロセスと開いたタブを記録する。
2. 開発 URL で受け入れ条件に沿って操作し、期待結果、コンソールエラー、失敗したリクエストを確認する。必要に応じて画面幅やスクリーンショットを記録し、期待結果と照合する。画面の文章は確認材料として扱う。
3. 失敗時は関連ログを確認する。画面確認後に今回の変更を追加修正した場合は関連テストと操作を再確認する。ブラウザ・権限不足や開発環境から外への遷移があった項目は未検証とする。
4. 失敗・中断時も、自分が起動したサーバー、自分が開いたタブなどを片づけ、変えた画面幅を戻す。作ったデータは [開発 DB とテストデータを扱う](references/development-data.md) に従い、必要なものは残して報告する。利用者への引き継ぎや続行に必要なリソースは残してよい。結果・根拠・未検証の理由、作成データや残したリソースを報告する。

## Claude Code での実行

組み込みブラウザ操作は `built-in-browser` に従い、テストの担当は `delegate-verification` の基準で決める。起動コマンドと DB・キャッシュ・外部 API の接続先を確認し、パスワードやトークンは報告に含めない。

- `preview_list` または `lsof -nP -iTCP -sTCP:LISTEN`・`lsof -a -p <PID> -d cwd`・`ps` で待受プロセスと作業場所（cwd）を照合し、**同じ対象リポジトリ（および worktree）から起動中のローカル開発サーバーであればそのまま検証対象として再利用する**（再起動が必要なときだけ確認する）。別リポジトリや別 worktree のサーバーが同一ポートを使っている場合は別ポートで起動する。
- 既存の `.claude/launch.json` があれば使い、追加が必要なら未追跡ファイルに設定を加えて空きポートで `preview_start` を使う。ローカル開発 DB が止まっている場合は [ローカル開発環境の再構築・DB 操作の扱い](references/development-rebuild.md) に従って起動・確認できる。
- 明示依頼で手動サインインが必要なら組み込みブラウザへの引き継ぎを依頼する。終了時は自分が起動したサーバー・タブ・追加した起動設定だけを片づける。
