# Claude Code で使うレビュー担当

| 用途 | 未設定時 | 主な追加候補と経路 |
| --- | --- | --- |
| 設計 | Fable（Agent `fable-reviewer`） | Astra（Codex CLI）、Carbon（`agy` CLI）、ほか `omni-review-config` で選べる候補（Sol・Opus） |
| 実装・設計適合 | Opus（Agent `opus-reviewer`） | Sol（Codex CLI）、Neon（`agy` CLI）、ほか `omni-review-config` で選べる候補（Astra・Fable） |

全担当に Root の推論レベルを渡す（空・`auto` は `high`）。対象モデルの上限を超える場合は、そのモデルが対応する最大の推論レベルで実行し、要求値と適用値を `status.json` に記録する。利用可能な全候補の確認と組み合わせ変更は `/omni-review-config` で行う。
