## OpenCode での実行

専用 CLI `agent-skills` を使って実行する。OpenCode 側の推論レベルやモデルに関わらず推論ティアは **`T3` 固定**（全員 `high`・既定タイムアウト 15 分）のため `--effort` は省略できる。

```bash
agent-skills configure-reviews --product opencode show
agent-skills configure-reviews --product opencode auto
agent-skills configure-reviews --product opencode probe [--root-model <Rootのモデル名>]
agent-skills configure-reviews --product opencode save --changes <実装担当名...>
agent-skills configure-reviews --product opencode reset
```

- OpenCode には単体既定のレビュー担当がない。`reset` 後は未設定状態になるため、通常の実装レビューを実行する前に再度 `auto` または `save` で外部 CLI 担当を設定する（単発の `--team` 指定を除く）。
- 記録用に `probe` へ `--root-model <Rootのモデル名>` を任意指定できる。
- `shell` ツールの実行が時間超過でバックグラウンドへ自動移行した場合は、完了通知を待ち、同じコマンドを再実行しない。
