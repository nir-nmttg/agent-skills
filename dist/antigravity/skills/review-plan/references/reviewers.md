# Antigravity で使うレビュー担当

| 用途 | 未設定時 | 追加できる担当と経路 |
| --- | --- | --- |
| 設計 | Neon（`agy` CLI） | Opus（Claude Code CLI）、Sol（Codex CLI） |
| 実装 | Neon（`agy` CLI） | Opus（Claude Code CLI）、Sol（Codex CLI） |

設計レビューでは、Root が上位モデル（`Carbon`・`Fable`・`Astra`）のセッションで `--root-model` を渡すと、設定済みの各社担当が自動で上位モデル（Carbon: `agy` CLI、Fable: Claude Code CLI、Astra: Codex CLI）に切り替わる（上位モデルは設定ファイルに保存不可）。

全担当に Root の推論レベルを `--effort` で渡し、ティア変換・上位モデル判定と記録のため `--root-model <Rootのモデル名>` も渡す（未指定時は 4 段階の Gemini 既定扱い）。

Root 系統と推論レベルを共通の内部ティア（`T1`〜`T6`：Codex・Claude は `low`→`T1`・`medium`→`T2`・`high`→`T3`・`xhigh`→`T4`・`max`→`T5`・`ultra`→`T6`、Carbon 以外の Gemini / 既定は `low`→`T1`・`medium`→`T3`・`high`→`T4`・`xhigh`→`T5`、Carbon は `low`→`T1`・`medium`→`T3`・`high`→`T5`、Gemini 4 に `max`/`ultra` は未提供）へ変換し、内部対応表（`scripts/review_providers.py`）を通じて各担当のモデルと推論レベルを決める（Carbon は `T1`=`low`・`T2`〜`T4`=`medium`・`T5`/`T6`=`high`、Neon は `T1`=`low`・`T2`/`T3`=`medium`・`T4`=`high`・`T5`/`T6`=`xhigh`、Fable・Opus は `T1`=`low`・`T2`=`medium`・`T3`=`high`・`T4`=`xhigh`・`T5`/`T6`=`max`〔`ultra` は `max` へ丸め〕、Astra・Sol は `T1`=`low`・`T2`=`medium`・`T3`=`high`・`T4`=`xhigh`・`T5`=`max`・`T6`=`ultra`）。Carbon・Neon は `agy models` の既知モデル順位に対して実在確認し、中間欠損時は品質優先で上位モデルへ丸め、上位もなければ次点へフォールバックする。

外部 CLI の実行タイムアウトは内部ティアに応じて全担当一律で決まる（`T1` 5 分 / `T2` 10 分 / `T3` 15 分 / `T4` 20 分 / `T5`・`T6` 30 分。延長が必要な場合は `--timeout <秒>` で上書きできる）。要求値・Root 系統（`root_family`）・内部ティア（`effort_tier`）・適用値（`effective_effort`）は `status.json` に記録する。組み合わせの確認・変更は `/configure-reviews` で行う。
