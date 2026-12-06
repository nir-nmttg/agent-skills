# Codex で使うレビュー担当

| 用途 | 未設定時 | 追加できる担当と経路 |
| --- | --- | --- |
| 設計 | Astra（サブエージェント `astra-reviewer`） | Opus（Claude Code CLI）、Carbon（`agy` CLI） |
| 実装・設計適合 | Astra（サブエージェント `astra-reviewer`） | Opus（Claude Code CLI）、Carbon（`agy` CLI） |

全担当に Root の推論レベルを渡す（`CODEX_THREAD_ID` から自動取得、取得できない場合は `--effort` で指定）。対象モデルの上限を超える場合は、そのモデルが対応する最大の推論レベルで実行し、要求値と適用値を `status.json` に記録する。組み合わせの確認・変更は `$configure-reviews` で行う。
