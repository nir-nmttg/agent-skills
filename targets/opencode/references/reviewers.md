# OpenCode で使うレビュー担当

| 用途 | 未設定・外部未ログイン時（単体既定） | 他社 CLI 利用可能時に切り替わる担当と経路 |
| --- | --- | --- |
| 実装レビュー | `root`（`followup-reviewer`・Root 同モデル継承 1 体） | Astra（Codex CLI）、Opus（Claude Code CLI）、Neon（`agy` CLI） |

OpenCode は未設定時（外部 CLI がすべて未ログインの場合や `reset` 後を含む）は `root`（Root 同モデル継承の読み取り専用サブエージェント `followup-reviewer` 1 体）で単体完結する。導入時の自動検出または `/configure-reviews`（`agent-skills configure-reviews --product opencode auto` または `agent-skills configure-reviews --product opencode save --changes <担当...>`）でログイン済みの他社 CLI が 1 件以上あれば、`root` を外して外部 CLI 担当のみに任せる（`root` と外部 CLI を混在させて 4 社目にすることはない）。

外部 CLI 担当を呼ぶ場合、OpenCode 側の推論レベルやモデルに関わらず推論ティアは **`T3` 固定**（Astra・Opus・Neon いずれも `high`、既定タイムアウト 15 分、`--timeout <秒>` で上書き可）となるため、`--effort` は省略できる（記録用に `--root-model <Rootのモデル名>` は任意指定可）。外部 CLI 担当を使う場合、対象コード・差分は設定した外部プロバイダ（OpenAI / Anthropic / Google）へ送信される。
