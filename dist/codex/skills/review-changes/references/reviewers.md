# Codex で使うレビュー担当

| 用途 | 未設定時 | 追加できる担当と経路 |
| --- | --- | --- |
| 設計 | Astra（サブエージェント `astra-reviewer`） | Opus（Claude Code CLI）、Carbon（`agy` CLI） |
| 実装 | Astra（サブエージェント `astra-reviewer`） | Opus（Claude Code CLI）、Neon（`agy` CLI） |

設計レビューでは、Root が上位モデル（`Astra`・`Fable`・`Carbon`）のセッションで `--root-model` を渡すと、`opus` が自動で `fable`（Claude Code CLI）に切り替わる。

全担当に Root の推論レベル（`CODEX_THREAD_ID` から自動取得、取得できない場合は `--effort`）を渡すと、スクリプトが担当ごとのモデル・推論レベルと外部 CLI タイムアウト（推論レベルに応じ 5〜30 分、`--timeout <秒>` で上書き可）を自動解決して `status.json` に記録する。組み合わせの確認・変更は `$configure-reviews` で行う。
