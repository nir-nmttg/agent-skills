## OpenCode での実行

専用 CLI `agent-skills` を使って実行する。OpenCode 側の推論レベルやモデルに関わらず推論ティアは **`T3` 固定**（全員 `high`・既定タイムアウト 15 分）のため `--effort` は省略できる。

```bash
agent-skills configure-reviews --product opencode show
agent-skills configure-reviews --product opencode auto
agent-skills configure-reviews --product opencode probe [--root-model <Rootのモデル名>]
agent-skills configure-reviews --product opencode save --changes <実装担当名...>
agent-skills configure-reviews --product opencode reset
```

- `auto` はログイン済みの他社 CLI（`astra`・`opus`・`neon`）があれば外部担当のみを保存し、1 件もなければ単体既定の `root`（Root 同モデル継承の `followup-reviewer` 1 体）へフォールバックする。
- `probe` は外部候補 3 体（`astra`・`opus`・`neon`）の実応答を確認する（記録用に `--root-model <Rootのモデル名>` を任意指定可）。`save --changes` には外部担当の 1〜3 体か `root` 単独を指定でき、`root` と外部担当の混在はできない（`reset` でも単体既定の `root` に戻す）。
- `shell` ツールの実行が時間超過でバックグラウンドへ自動移行した場合は、完了通知を待ち、同じコマンドを再実行しない。
