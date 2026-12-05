# Antigravity で使うレビュー担当

| 用途 | 未設定時 | 追加できる担当と経路 |
| --- | --- | --- |
| 設計 | Carbon（`agy` CLI） | Fable（Claude Code CLI）、Astra（Codex CLI） |
| 実装・設計適合 | Neon（`agy` CLI） | Opus（Claude Code CLI）、Sol（Codex CLI） |

全担当に Root の推論レベルを `--effort` で渡す。対象モデルの上限を超える場合は、そのモデルが対応する最大の推論レベルで実行し、要求値と適用値を `status.json` に記録する。組み合わせの確認・変更は `/omni-review-config` で行う。
