# Claude Code で使うレビュー担当

| 用途 | 未設定時 | 追加できる担当と経路 |
| --- | --- | --- |
| 設計 | Opus（Agent `opus-reviewer`） | Astra（Codex CLI）、Carbon（`agy` CLI） |
| 実装・設計適合 | Opus（Agent `opus-reviewer`） | Astra（Codex CLI）、Carbon（`agy` CLI） |

全担当に Root の推論レベルを渡す（空・`auto` は `high`）。対象モデルの上限を超える場合は、そのモデルが対応する最大の推論レベルで実行し、要求値と適用値を `status.json` に記録する。利用可能な全候補の確認と組み合わせ変更は `/configure-reviews` で行う。
