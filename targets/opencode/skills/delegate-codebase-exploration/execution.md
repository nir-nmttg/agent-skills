## OpenCode での実行

OpenCode の Root はオーケストレーターに専念し、広範囲の調査は `agent-skills delegate` 経由で Claude Code CLI（Haiku・読み取り専用）へ委任する。

依頼内容（質問・対象・検索範囲・手がかり、秘密情報除外）を対象 checkout 外の一時ファイル（`/tmp/<slug>-explore.md` 等）に書き、次を実行する。

```bash
agent-skills delegate explore [--cd <dir>] --request-file <依頼ファイル> [--timeout <秒>]
```

- 調査対象のコードは外部プロバイダ（Anthropic）へ送信される。秘密情報を含めないこと。
- 外部 CLI の未導入・未ログイン等で失敗した場合は、Root や組み込みサブエージェント（`explore` 等）では代替せず停止し、原因と対処（未ログインなら `claude auth login`）を案内する。
- `shell` ツールの実行が時間超過でバックグラウンドへ自動移行した場合は、完了通知を待ち、同じコマンドを再実行しない。
