# Codex で使うレビュー担当

| 用途 | 未設定時 | 追加できる担当と経路 |
| --- | --- | --- |
| 設計 | Sol（サブエージェント `sol-reviewer`） | Opus（Claude Code CLI）、Neon（`agy` CLI） |
| 実装 | Sol（サブエージェント `sol-reviewer`） | Opus（Claude Code CLI）、Neon（`agy` CLI） |

設計レビューでは、Root が上位モデル（`Astra`・`Fable`・`Carbon`）のセッションで `--root-model` を渡すと、設定済みの各社担当が自動で上位モデル（Astra: サブエージェント `astra-reviewer`、Fable: Claude Code CLI、Carbon: `agy` CLI）に切り替わる（上位モデルは設定ファイルに保存不可）。

全担当に Root の推論レベルを渡す（`CODEX_THREAD_ID` から自動取得、取得できない場合は `--effort` で指定）。Root の推論レベルを共通の内部ティア（`T1`〜`T6`：`low`→`T1`・`medium`→`T2`・`high`→`T3`・`xhigh`→`T4`・`max`→`T5`・`ultra`→`T6`）へ変換し、内部対応表（`scripts/review_providers.py`）を通じて各担当のモデルと推論レベルを決める（Astra・Sol は `T1`=`low`・`T2`=`medium`・`T3`=`high`・`T4`=`xhigh`・`T5`=`max`・`T6`=`ultra`、Fable・Opus は `T1`=`low`・`T2`=`medium`・`T3`=`high`・`T4`=`xhigh`・`T5`/`T6`=`max`〔`ultra` は `max` へ丸め〕、Carbon は `T1`=`low`・`T2`〜`T4`=`medium`・`T5`/`T6`=`high`、Neon は `T1`=`low`・`T2`/`T3`=`medium`・`T4`=`high`・`T5`/`T6`=`xhigh`）。Carbon・Neon は `agy models` の既知モデル順位に対して実在確認し、中間欠損時は品質優先で上位モデルへ丸め、上位もなければ次点へフォールバックする。

外部 CLI の実行タイムアウトは内部ティアに応じて全担当一律で決まる（`T1` 5 分 / `T2` 10 分 / `T3` 15 分 / `T4` 20 分 / `T5`・`T6` 30 分。延長が必要な場合は `--timeout <秒>` で上書きできる）。要求値・Root 系統（`root_family`）・内部ティア（`effort_tier`）・適用値（`effective_effort`）は `status.json` に記録する。組み合わせの確認・変更は `$configure-reviews` で行う。
