## OpenCode での実行

OpenCode の Root はオーケストレーターに専念し、テスト全体・複数検査・ビルド・長い CI ログの調査は `agent-skills delegate` 経由で Codex CLI（Luna）へ委任する。

確認範囲・コマンド・条件（秘密情報除外）を対象 checkout 外の一時ファイル（`/tmp/<slug>-check.md` 等）に書き、次を実行する。

```bash
agent-skills delegate check [--cd <dir>] --request-file <依頼ファイル> [--read-only] [--allow-dirty] [--allow-edits] [--timeout <秒>]
```

- ログ解析・静的確認のみの場合は `--read-only` を付ける。
- テスト・ビルド実行（既定）では未コミット変更の上書き防止のため、メイン作業ツリーが dirty な場合は停止する。変更反映前の隔離 worktree を `--cd` に渡すか作業ツリーを clean にしてから実行する（上書きリスクを承知で実行する場合のみ `--allow-dirty`、ユーザーが自動修正を依頼した場合のみ `--allow-edits` を付ける）。
- CI ログを調べる場合は、ホスト側で Root が `gh` を使って `/tmp` 配下に保存したファイルを依頼内で渡す。
- 対象コードとログは外部プロバイダ（OpenAI）へ送信される。秘密情報を含めないこと。
- 外部 CLI の未導入・未ログイン等で失敗した場合は、Root や組み込みサブエージェントでは代替せず停止し、原因と対処（未ログインなら `codex login`）を案内する。
- `shell` ツールの実行が時間超過でバックグラウンドへ自動移行した場合は、完了通知を待ち、同じコマンドを再実行しない。
