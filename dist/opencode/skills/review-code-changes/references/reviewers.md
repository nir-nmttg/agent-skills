# OpenCode で使うレビュー担当

| 用途 | 未設定時 | 選べる担当と経路 |
| --- | --- | --- |
| 実装レビュー | なし（起動前に停止） | Astra（Codex CLI）、Opus（Claude Code CLI）、Neon（`agy` CLI） |

OpenCode はオーケストレーターに徹し、自社既定のレビュー担当を持たない。導入時の自動検出または `/configure-reviews`（`agent-skills configure-reviews --product opencode auto` または `agent-skills configure-reviews --product opencode save --changes <担当...>`）で設定した外部 CLI 担当を使う。未設定時は単発の `--team` 指定がない限り起動前に停止する。

OpenCode 側の推論レベルやモデルに関わらず推論ティアは **`T3` 固定**（Astra・Opus・Neon いずれも `high`、既定タイムアウト 15 分、`--timeout <秒>` で上書き可）となるため、`--effort` は省略できる（記録用に `--root-model <Rootのモデル名>` は任意指定可）。対象コード・差分は設定した外部プロバイダ（OpenAI / Anthropic / Google）へ送信される。
