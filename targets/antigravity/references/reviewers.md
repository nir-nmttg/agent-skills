# Antigravity で使うレビュー担当

| 用途 | 未設定時 | 追加できる担当と経路 |
| --- | --- | --- |
| 実装レビュー | Neon（`agy` CLI） | Opus（Claude Code CLI）、Astra（Codex CLI） |

全担当に Root の推論レベル（`--effort`）と `--root-model <Rootのモデル名>`（未指定時は 4 段階 Gemini 既定扱い）を渡すと、スクリプトが担当ごとのモデル・推論レベルと外部 CLI タイムアウト（推論レベルに応じ 5〜30 分、`--timeout <秒>` で上書き可）を自動解決して `status.json` に記録する。組み合わせの確認・変更は `/configure-reviews` で行う。
