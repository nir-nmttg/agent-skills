# Claude Code で使うレビュー担当

| 用途 | 未設定時 | 追加できる担当と経路 |
| --- | --- | --- |
| 設計 | Opus（Agent `opus-reviewer`） | Astra（Codex CLI）、Carbon（`agy` CLI） |
| 実装・設計適合 | Opus（Agent `opus-reviewer`） | Astra（Codex CLI）、Carbon（`agy` CLI） |

全担当に Root の推論レベルを渡す（空・`auto` は `high`）。Carbon は Codex 基準で相対変換する（`ultra`/`max`/`xhigh`→`high`、`high`/`medium`→`medium`、`low`→`low`）。対象モデルの上限を超える場合はその上限で実行し、要求値と適用値を `status.json` に記録する。外部 CLI の実行タイムアウトは適用後の推論レベルに応じて決まる（`low` 5 分 / `medium` 10 分 / `high` 15 分 / `xhigh` 20 分 / `max`・`ultra` 30 分。延長が必要な場合は `--timeout <秒>` で上書きできる）。利用可能な全候補の確認と組み合わせ変更は `/configure-reviews` で行う。
