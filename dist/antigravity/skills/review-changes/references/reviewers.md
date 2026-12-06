# Antigravity で使うレビュー担当

| 用途 | 未設定時 | 追加できる担当と経路 |
| --- | --- | --- |
| 設計 | Carbon（`agy` CLI） | Opus（Claude Code CLI）、Astra（Codex CLI） |
| 実装・設計適合 | Carbon（`agy` CLI） | Opus（Claude Code CLI）、Astra（Codex CLI） |

全担当に Root の推論レベルを `--effort` で渡す（Root が Gemini 以外のモデルのときは `--root-model <Rootのモデル名>` も渡す）。Gemini が Root の場合は Carbon も同じ推論レベルで実行し、対象モデルの上限を超えるときだけ上限へ丸める。Gemini 以外が Root の場合は Codex 基準で Carbon を相対変換する（`ultra`/`max`/`xhigh`→`high`、`high`/`medium`→`medium`、`low`→`low`）。外部 CLI の実行タイムアウトは適用後の推論レベルに応じて決まる（`low` 5 分 / `medium` 10 分 / `high` 15 分 / `xhigh` 20 分 / `max`・`ultra` 30 分。延長が必要な場合は `--timeout <秒>` で上書きできる）。要求値と適用値は `status.json` に記録する。組み合わせの確認・変更は `/configure-reviews` で行う。
