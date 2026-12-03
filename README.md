# agent-skills

Claude Code と Codex で開発・リファクタリングを進めるための汎用スキル集。

## できること

```mermaid
flowchart TB
    Claude["Claude Code"] --> Both["両方でできること"]
    Codex["Codex"] --> Both

    Both -->|条件に応じて自動| Dev["開発を進める<br/>設計・実装・確認・レビュー・報告"]
    Both -->|指定して使う| Refactor["既存コードを整える<br/>個別作業・6 工程の一括整備"]

    Both -->|指定して使う| GitHub["GitHub と作業状況の確認<br/>次の作業の提案・スキル集の更新"]
    Codex -->|指定して使う| Files["ファイルを改名<br/>内容から日付と名前を付ける"]
```

- **Claude Code** は Haiku に探索・実装・確認を任せ、Claude と Codex でクロスレビューする。
- **Codex** は Luna に探索・実装・確認を任せ、Codex のモデル同士でレビューする。

## はじめに

このリポジトリのメイン checkout のルートで実行する。

```bash
scripts/link-skills.sh
```

Claude Code は `/スキル名`、Codex は `$スキル名` で呼ぶ。\
導入後は Claude Code で `/skills-preflight`、Codex で `$skills-preflight` を実行する。 [Claude Code](.claude/skills/skills-preflight/SKILL.md) · [Codex](.agents/skills/skills-preflight/SKILL.md)

<details>
<summary>リンク先と使う機能ごとの前提</summary>

- `--claude` / `--codex` で片方だけをリンクできる。
- リンク先は Claude Code が `~/.claude/skills/`・`~/.claude/agents/`、Codex が `~/.agents/skills/`・`~/.codex/agents/`。
- `CLAUDE_CONFIG_DIR` があれば Claude Code 用をその配下に、`CODEX_HOME` があれば Codex のサブエージェントをその配下にリンクする。
- このリポジトリで追跡する定義をリンクし、同名のファイルや別の場所への有効なリンクは保つ。
- スキルの追加・改名・削除後は再実行する。\
  反映されなければ、新しいセッションを始めるか Codex を再起動する。

### 自動のレビュー・委任で使う前提

| 前提 | 使う場面 |
| --- | --- |
| `codex` のログイン | Claude Code のクロスレビューの Codex 担当、Codex のレビュー |
| `perl` | Claude Code のクロスレビュー、実装の委任、一括整備 |
| `jq` | Claude Code のクロスレビューの Codex 担当、Haiku への実装委任 |
| Git と Python 3.9 以降 | Codex のレビュー、Luna への実装・確認の委任 |
| GPT-6 Luna を指定できるサブエージェント | Codex の探索・実装・確認の委任 |
| メインが auto モードと確認できる | Claude Code で実装を Haiku に委任するとき |

### スキル固有の前提

| 前提 | 使う場面 |
| --- | --- |
| `gh` のログイン | gh-todo、whats-next の PR 確認、CI のログ確認 |
| デスクトップアプリ | session-status-emoji |
| 組み込みブラウザ | ui-behavior-check |
| Python 3.9 以降 | rename-files-by-content、Codex の codebase-cleanup-workflow |
| macOS・Linux（WSL を含む） | luna-implementation の worktree 補助、Codex の codebase-cleanup-workflow |
| 未コミットの変更がない Git 作業ツリー | codebase-cleanup-workflow |

</details>

## スキルを探す

<details>
<summary>Claude Code 用</summary>

### Claude Code 用スキル一覧

#### 自動で使われるスキル

| スキル | できること | 使う場面 |
| --- | --- | --- |
| [session-status-emoji](.claude/skills/session-status-emoji/SKILL.md) | セッション名に作業段階を表示する | デスクトップの初回・段階変更・ターン終了 |
| [haiku-explore](.claude/skills/haiku-explore/SKILL.md) | コードの探索を Haiku に任せる | 検索範囲が広いとき |
| [plan-cross-review](.claude/skills/plan-cross-review/SKILL.md) | 設計を Astra と Fable にレビューさせる | 設計判断を含む計画の提示・実装前 |
| [haiku-implementation](.claude/skills/haiku-implementation/SKILL.md) | コードや文書の編集を Haiku に任せる | 要件と確認方法が明確な編集 |
| [haiku-check](.claude/skills/haiku-check/SKILL.md) | テスト・lint・CI ログの確認を Haiku に任せる | 長い出力や失敗の切り分け |
| [architecture-alignment-cross-review](.claude/skills/architecture-alignment-cross-review/SKILL.md) | 既存設計への適合を Sol と Opus に確認させる | 構造上の判断を含む変更のテスト後 |
| [ui-behavior-check](.claude/skills/ui-behavior-check/SKILL.md) | ブラウザで画面の挙動を確かめる | Web の画面や操作が変わるとき |
| [implementation-cross-review](.claude/skills/implementation-cross-review/SKILL.md) | 差分を Sol と Opus、高リスクなら Astra と Fable にレビューさせる | 完了報告・コミット・PR の前 |
| [japanese-report](.claude/skills/japanese-report/SKILL.md) | 前提・変更前後・確認結果を文章・表・図で伝える | 報告・進捗・質問を書くとき |

#### リファクタリング用スキル

| 工程 | スキル | できること |
| --- | --- | --- |
| 1〜6 | [codebase-cleanup-workflow](.claude/skills/codebase-cleanup-workflow/SKILL.md) | 6 工程を順に実施し、検証・レビュー・コミットを記録する |
| 1 | [architecture-alignment-refactor](.claude/skills/architecture-alignment-refactor/SKILL.md) | 既存の設計方針から外れた責務や依存を直す |
| 2 | [overengineering-refactor](.claude/skills/overengineering-refactor/SKILL.md) | 過剰な抽象化や未使用コードを取り除く |
| 3 | [code-structure-refactor](.claude/skills/code-structure-refactor/SKILL.md) | 責務の混在や重複を整理する |
| 4 | [test-suite-refactor](.claude/skills/test-suite-refactor/SKILL.md) | 検出力を保ちながらテストを整理する |
| 5 | [code-order-refactor](.claude/skills/code-order-refactor/SKILL.md) | 挙動を保ちながら宣言を並べ替える |
| 6 | [docs-align-with-code](.claude/skills/docs-align-with-code/SKILL.md) | 文書を現在の実装に合わせる |

#### 指定して使うスキル

| スキル | できること |
| --- | --- |
| [whats-next](.claude/skills/whats-next/SKILL.md) | 進捗から次の作業を一つ提案する |
| [gh-todo](.claude/skills/gh-todo/SKILL.md) | 自分が対応する GitHub の Issue・PR・メンションを一覧にする |
| [skills-update](.claude/skills/skills-update/SKILL.md) | スキル集の更新・リンク・確認をまとめて行う |

</details>

<details>
<summary>Codex 用</summary>

### Codex 用スキル一覧

使う場面が「—」のスキルは、`$スキル名` で指定して使う。

| スキル | できること | 使う場面 |
| --- | --- | --- |
| [session-status-emoji](.agents/skills/session-status-emoji/SKILL.md) | チャット名に作業段階を表示する | デスクトップの初回・段階変更・ターン終了 |
| [luna-explore](.agents/skills/luna-explore/SKILL.md) | コードの探索を Luna に任せる | 検索範囲が広いとき |
| [plan-review](.agents/skills/plan-review/SKILL.md) | 設計を Astra と Sol にレビューさせる | 設計判断を含む計画の提示・実装前 |
| [luna-implementation](.agents/skills/luna-implementation/SKILL.md) | コードや文書の編集を Luna に任せる | 要件と確認方法が明確な編集 |
| [luna-check](.agents/skills/luna-check/SKILL.md) | テスト・lint・CI ログの確認を Luna に任せる | 長い出力や失敗の切り分け |
| [architecture-alignment-review](.agents/skills/architecture-alignment-review/SKILL.md) | 既存設計への適合を Sol と Terra に確認させる | 構造上の判断を含む変更のテスト後 |
| [ui-behavior-check](.agents/skills/ui-behavior-check/SKILL.md) | ブラウザで画面の挙動を確かめる | Web の画面や操作が変わるとき |
| [implementation-review](.agents/skills/implementation-review/SKILL.md) | 差分を Sol と Terra、高リスクなら Astra と Sol にレビューさせる | 動作や説明の意味が変わる変更の完了前 |
| [japanese-report](.agents/skills/japanese-report/SKILL.md) | 前提・変更前後・確認結果を文章・表・図で伝える | 報告・進捗・質問を書くとき |
| [codebase-cleanup-workflow](.agents/skills/codebase-cleanup-workflow/SKILL.md) | 6 工程を順に実施し、検証・レビュー・コミットを記録する | — |
| [architecture-alignment-refactor](.agents/skills/architecture-alignment-refactor/SKILL.md) | 既存の設計方針から外れた責務や依存を直す | — |
| [overengineering-refactor](.agents/skills/overengineering-refactor/SKILL.md) | 過剰な抽象化や未使用コードを取り除く | — |
| [code-structure-refactor](.agents/skills/code-structure-refactor/SKILL.md) | 責務の混在や重複を整理する | — |
| [test-suite-refactor](.agents/skills/test-suite-refactor/SKILL.md) | 検出力を保ちながらテストを整理する | — |
| [code-order-refactor](.agents/skills/code-order-refactor/SKILL.md) | 挙動を保ちながら宣言を並べ替える | — |
| [docs-align-with-code](.agents/skills/docs-align-with-code/SKILL.md) | 文書を現在の実装に合わせる | — |
| [gh-todo](.agents/skills/gh-todo/SKILL.md) | 自分が対応する GitHub の Issue・PR・メンションを一覧にする | — |
| [whats-next](.agents/skills/whats-next/SKILL.md) | チャットと作業状況から次の行動を一つ提案する | — |
| [skills-update](.agents/skills/skills-update/SKILL.md) | スキル集を更新し、Codex 用リンクと事前確認を行う | — |

</details>

<details>
<summary>開発以外のスキル</summary>

### 開発以外のスキル

| スキル | エージェント | できること |
| --- | --- | --- |
| [rename-files-by-content](.agents/skills/rename-files-by-content/SKILL.md) | Codex | 内容に合わせてファイルを `YYYY-MM-DD_名前.拡張子` に改名する |

</details>

## 関連情報

- [スキルの追加・変更ルール](AGENTS.md)
- [Claude Code・Codex 用のセキュリティ監査スキル](https://github.com/nir-nmttg/security-audit-workflow)
- [README を設計判断の記録に使う例](https://gist.github.com/nir-nmttg/84d8e13fa9904cbfe56d05b1a7e90970)
- [MIT License](LICENSE)
