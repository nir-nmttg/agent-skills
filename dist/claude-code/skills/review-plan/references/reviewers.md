# Claude Code で使うレビュー担当

| 用途 | 未設定時 | 追加できる担当と経路 |
| --- | --- | --- |
| 設計 | Opus（Agent `opus-reviewer`） | Sol（Codex CLI）、Neon（`agy` CLI） |
| 実装 | Opus（Agent `opus-reviewer`） | Sol（Codex CLI）、Neon（`agy` CLI） |

設計レビューでは、Root が上位モデル（`Fable`・`Astra`・`Carbon`）のセッションで `--root-model` を渡すと、設定済みの各社担当が自動で上位モデル（Fable: Agent `fable-reviewer`、Astra: Codex CLI、Carbon: `agy` CLI）に切り替わる（上位モデルは設定ファイルに保存不可）。

全担当に Root の推論レベル（空・`auto` は `high`）を渡すと、スクリプトが担当ごとのモデル・推論レベルと外部 CLI タイムアウト（推論レベルに応じ 5〜30 分、`--timeout <秒>` で上書き可）を自動解決して `status.json` に記録する。組み合わせの確認・変更は `/configure-reviews` で行う。
