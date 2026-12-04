# 担当モデル

各レビューは指定された3担当を独立した会話で起動する。実際に利用できるかを実行前に確認し、モデル ID が一覧にない担当は欠員として記録する。

| スキル | 担当 | CLI | 固定モデル ID |
| --- | --- | --- | --- |
| `plan-review` | Carbon | `agy` headless | `gemini-4-carbon-high` |
| `plan-review` | Fable | Claude Code CLI | `claude-fable-5-2` |
| `plan-review` | Astra | `codex exec` | `gpt-6.2-astra` |
| `implementation-review` | Neon | `agy` headless | `gemini-4-neon-xhigh` |
| `implementation-review` | Opus | `agy` headless | `claude-opus-5-5-high` |
| `implementation-review` | Sol | `codex exec` | `gpt-6.2-sol` |
| `architecture-alignment-review` | Neon | `agy` headless | `gemini-4-neon-xhigh` |
| `architecture-alignment-review` | Opus | `agy` headless | `claude-opus-5-5-high` |
| `architecture-alignment-review` | Sol | `codex exec` | `gpt-6.2-sol` |

モデル ID の自動切り替えや自動 fallback は使わない。失敗した担当は理由を記録する。欠員を後で補うときも、固定済み `prompt.md` を使い `--only` で該当担当を再実行する。代替モデルの返答は元の担当の完了として数えない。
