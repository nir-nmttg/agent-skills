# Codex で使うレビュー担当

| 用途 | 未設定時 | 追加できる担当と経路 |
| --- | --- | --- |
| 実装レビュー | Astra（サブエージェント `astra-reviewer`） | Opus（Claude Code CLI）、Neon（`agy` CLI） |

全担当に Root の推論レベル（`CODEX_THREAD_ID` から自動取得、取得できない場合は `--effort`）を渡すと、スクリプトが担当ごとのモデル・推論レベルと外部 CLI タイムアウト（推論レベルに応じ 5〜30 分、`--timeout <秒>` で上書き可）を自動解決して `status.json` に記録する。組み合わせの確認・変更は `$configure-reviews` で行う。
