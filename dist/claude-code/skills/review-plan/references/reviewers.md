# Claude Code で使うレビュー担当

| 用途 | 未設定時 | 追加できる担当と経路 |
| --- | --- | --- |
| 設計 | Fable（Agent `fable-reviewer`） | Astra（Codex CLI）、Carbon（`agy` CLI） |
| 実装・設計適合 | Opus（Agent `opus-reviewer`） | Astra（Codex CLI）、Carbon（`agy` CLI） |

全担当に Root の推論レベルを渡す（空・`auto` は `high`）。Root の系統（`claude`）と推論レベルを共通の内部ティア（`T1`〜`T6`：`low`→`T1`・`medium`→`T2`・`high`→`T3`・`xhigh`→`T4`・`max`→`T5`・`ultra`→`T6`）へ変換し、内部対応表（`scripts/review_providers.py`）を通じて各担当のモデルと推論レベルを決める（Fable・Opus は `T1`=`low`・`T2`=`medium`・`T3`=`high`・`T4`=`xhigh`・`T5`/`T6`=`max`〔`ultra` は `max` へ丸め〕、Astra は `T1`=`low`・`T2`=`medium`・`T3`=`high`・`T4`=`xhigh`・`T5`=`max`・`T6`=`ultra`、Carbon は `T1`=`low`・`T2`/`T3`=`medium`・`T4`〜`T6`=`high`〔`low`→`low`・`medium`/`high`→`medium`・`xhigh`/`max`/`ultra`→`high`〕）。Carbon は `agy models` の既知モデル順位に対して実在確認し、上限超過時のみ上限へ丸め、中間欠損時は利用不可とする。

外部 CLI の実行タイムアウトは適用後の推論レベルに応じて決まる（`low` 5 分 / `medium` 10 分 / `high` 15 分 / `xhigh` 20 分 / `max`・`ultra` 30 分。延長が必要な場合は `--timeout <秒>` で上書きできる）。要求値・Root 系統（`root_family`）・内部ティア（`effort_tier`）・適用値（`effective_effort`）は `status.json` に記録する。利用可能な全候補の確認と組み合わせ変更は `/configure-reviews` で行う。
