# Antigravity で使うレビュー担当

| 用途 | 未設定時 | 追加できる担当と経路 |
| --- | --- | --- |
| 設計 | Carbon（`agy` CLI） | Fable（Claude Code CLI）、Astra（Codex CLI） |
| 実装・設計適合 | Carbon（`agy` CLI） | Opus（Claude Code CLI）、Astra（Codex CLI） |

全担当に Root の推論レベルを `--effort` で渡す。Gemini 以外が Root の場合は `--root-model <Rootのモデル名>` を必ず渡す（省略すると Gemini 系統として扱われ、Carbon だけでなく Fable・Opus・Astra の推論レベルも Gemini 基準へ変換されるため）。

Root の系統（`gemini` / `claude` / `codex`）と推論レベルを共通の内部ティア（`T1`〜`T6`）へ変換し、内部対応表（`scripts/review_providers.py`）を通じて各担当のモデルと推論レベルを決める（入力は Gemini 系統が `low`→`T1`・`medium`→`T3`・`high`→`T4`〔`xhigh`→`T4`・`max`→`T5`・`ultra`→`T6`〕、Codex・Claude 系統が `low`→`T1`・`medium`→`T2`・`high`→`T3`・`xhigh`→`T4`・`max`→`T5`・`ultra`→`T6`。出力は Carbon が `T1`=`low`・`T2`/`T3`=`medium`・`T4`〜`T6`=`high`、Fable・Opus が `T1`=`low`・`T2`=`medium`・`T3`=`high`・`T4`=`xhigh`・`T5`/`T6`=`max`、Astra が `T1`=`low`・`T2`=`medium`・`T3`=`high`・`T4`=`xhigh`・`T5`=`max`・`T6`=`ultra`）。実質的に Gemini が Root の場合は Carbon が `low`/`medium`/`high` 同値（`xhigh` 以上は `high`）・Fable・Opus と Astra が `low`→`low`・`medium`→`high`・`high`→`xhigh` となり、Codex・Claude が Root の場合は Carbon が `low`→`low`・`medium`/`high`→`medium`・`xhigh`/`max`/`ultra`→`high`・Fable・Opus が `ultra`→`max` となる。Carbon は `agy models` の既知モデル順位に対して実在確認し、上限超過時のみ上限へ丸め、中間欠損時は利用不可とする。

外部 CLI の実行タイムアウトは適用後の推論レベルに応じて決まる（`low` 5 分 / `medium` 10 分 / `high` 15 分 / `xhigh` 20 分 / `max`・`ultra` 30 分。延長が必要な場合は `--timeout <秒>` で上書きできる）。要求値・Root 系統（`root_family`）・内部ティア（`effort_tier`）・適用値（`effective_effort`）は `status.json` に記録する。組み合わせの確認・変更は `/configure-reviews` で行う。
