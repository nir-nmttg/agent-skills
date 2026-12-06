# Codex で使うレビュー担当

| 用途 | 未設定時 | 追加できる担当と経路 |
| --- | --- | --- |
| 設計 | Astra（サブエージェント `astra-reviewer`） | Opus（Claude Code CLI）、Carbon（`agy` CLI） |
| 実装・設計適合 | Astra（サブエージェント `astra-reviewer`） | Opus（Claude Code CLI）、Carbon（`agy` CLI） |

全担当に Root の推論レベルを渡す（`CODEX_THREAD_ID` から自動取得、取得できない場合は `--effort` で指定）。Carbon は Codex 基準で相対変換する（`ultra`/`max`/`xhigh`→`high`、`high`/`medium`→`medium`、`low`→`low`）。対象モデルの上限を超える場合はその上限で実行し、要求値と適用値を `status.json` に記録する。外部 CLI の実行タイムアウトは適用後の推論レベルに応じて決まる（`low` 5 分 / `medium` 10 分 / `high` 15 分 / `xhigh` 20 分 / `max`・`ultra` 30 分。延長が必要な場合は `--timeout <秒>` で上書きできる）。組み合わせの確認・変更は `$configure-reviews` で行う。
