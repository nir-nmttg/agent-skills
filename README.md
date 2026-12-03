# agent-skills

Claude Code と Codex で使える汎用スキル集。

## できること

```mermaid
---
config:
  flowchart:
    nodeSpacing: 24
    padding: 14
---
flowchart TB
    accTitle: Claude Code と Codex でできること
    accDescr {
        agent-skills は Claude Code と Codex に対応する。
        開発では探索・設計から実装、テスト・レビュー、日本語での報告へ進む。
        既存コードの整備、GitHub などの作業整理、書類の改名はスキル名を指定して行う。
    }
    Claude["Claude Code"] --> Skills["agent-skills"]
    Codex["Codex"] --> Skills

    Skills -->|条件に応じて自動| Dev["開発を進める<br/>探索からレビューまで<br/>日本語で報告"]
    Skills -->|指定して使う| Refactor["既存コードを整える<br/>個別作業・6 工程一括"]
    Skills -->|指定して使う| Tasks["作業を管理する<br/>次の一手・GitHub の担当<br/>スキル集の更新"]
    Skills -->|指定して使う| Files["書類を整理する<br/>内容から日付と名前で改名"]
```

| 開発での役割 | Claude Code | Codex |
| --- | --- | --- |
| コード探索・編集・ログ確認を委任 | Haiku（推論レベル `max`） | Luna（推論レベル `max`） |
| 設計・実装を独立レビュー | Claude と Codex の組み合わせ | Codex のモデル同士で完結 |

## ディレクトリ構成

| 編集するもの | Claude Code | Codex |
| --- | --- | --- |
| スキルとその補助ファイル | [claude/skills/](claude/skills/) | [codex/skills/](codex/skills/) |
| サブエージェントの定義 | [claude/agents/](claude/agents/)（Markdown） | [codex/agents/](codex/agents/)（TOML） |

両環境で共有する判断基準は [references/](references/)、共通処理と導入・更新のコマンドは [scripts/](scripts/) に置く。\
Codex 専用の導入確認は [codex/check-skills.sh](codex/check-skills.sh)、スキルの実行結果は `artifacts/` にある。

## はじめに

このリポジトリのメイン checkout のルートで実行し、両環境が読み込むユーザー用ディレクトリに定義をリンクする。

```bash
scripts/link-skills.sh
```

Claude Code は `/スキル名`、Codex は `$スキル名` で呼ぶ。\
導入後は Claude Code で `/skills-preflight`、Codex で `$skills-preflight` を実行する。 [Claude Code](claude/skills/skills-preflight/SKILL.md) · [Codex](codex/skills/skills-preflight/SKILL.md)

旧配置（`.claude/skills/`、`.agents/skills/` など）から移行するときは、メイン checkout に新しい配置を取り込んでから `scripts/link-skills.sh --all` を一度実行する。\
sparse checkout を使っている場合は、利用する定義と補助ファイルの新しいパスを展開してからリンクする。\
別の worktree で作業するときも、両環境はユーザー用のリンクからメイン checkout の定義を読み込む。

`skills-update` は共有の checkout を更新し、呼び出した環境のリンクを整えて導入状態を確認する。\
すでに両環境が同じ checkout をリンクしていれば、本文の変更は両方に反映される。\
両環境のリンク作成・整理と導入確認をまとめて行うには `bash scripts/update-skills.sh --all` を使う。\
両環境を更新する旧版の `/skills-update` から移行する場合は、変更のないメイン checkout の既定ブランチを先に `origin` の現行版まで fast-forward してから、新しい入口を使う。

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
| `git sparse-checkout check-rules` | 一部のディレクトリだけを展開したスキル集での単独更新 |

</details>

## スキルを探す

Claude Code は `/スキル名`、Codex は `$スキル名` で呼ぶ。

### 自動で使われるスキル

#### Claude Code 用

| スキル | できること | 使う場面 |
| --- | --- | --- |
| [session-status-emoji](claude/skills/session-status-emoji/SKILL.md) | セッション名に作業段階を表示する | デスクトップの初回・段階変更・ターン終了 |
| [haiku-explore](claude/skills/haiku-explore/SKILL.md) | コードの探索を Haiku に任せる | 検索範囲が広いとき |
| [plan-cross-review](claude/skills/plan-cross-review/SKILL.md) | 設計を Astra と Fable にレビューさせる | 設計判断を含む計画の提示・実装前 |
| [haiku-implementation](claude/skills/haiku-implementation/SKILL.md) | コードや文書の編集を Haiku に任せる | 要件と確認方法が明確な編集 |
| [haiku-check](claude/skills/haiku-check/SKILL.md) | テスト・lint・CI ログの確認を Haiku に任せる | 長い出力や失敗の切り分け |
| [architecture-alignment-cross-review](claude/skills/architecture-alignment-cross-review/SKILL.md) | 既存設計への適合を Sol と Opus に確認させる | 構造上の判断を含む変更のテスト後 |
| [ui-behavior-check](claude/skills/ui-behavior-check/SKILL.md) | ブラウザで画面の挙動を確かめる | Web の画面や操作が変わるとき |
| [implementation-cross-review](claude/skills/implementation-cross-review/SKILL.md) | 差分を Sol と Opus、高リスクなら Astra と Fable にレビューさせる | 完了報告・コミット・PR の前 |
| [japanese-report](claude/skills/japanese-report/SKILL.md) | 前提・変更前後・確認結果を文章・表・図で伝える | 報告・進捗・質問を書くとき |

#### Codex 用

| スキル | できること | 使う場面 |
| --- | --- | --- |
| [session-status-emoji](codex/skills/session-status-emoji/SKILL.md) | チャット名に作業段階を表示する | デスクトップの初回・段階変更・ターン終了 |
| [luna-explore](codex/skills/luna-explore/SKILL.md) | コードの探索を Luna に任せる | 検索範囲が広いとき |
| [plan-review](codex/skills/plan-review/SKILL.md) | 設計を Astra と Sol にレビューさせる | 設計判断を含む計画の提示・実装前 |
| [luna-implementation](codex/skills/luna-implementation/SKILL.md) | コードや文書の編集を Luna に任せる | 要件と確認方法が明確な編集 |
| [luna-check](codex/skills/luna-check/SKILL.md) | テスト・lint・CI ログの確認を Luna に任せる | 長い出力や失敗の切り分け |
| [architecture-alignment-review](codex/skills/architecture-alignment-review/SKILL.md) | 既存設計への適合を Sol と Terra に確認させる | 構造上の判断を含む変更のテスト後 |
| [ui-behavior-check](codex/skills/ui-behavior-check/SKILL.md) | ブラウザで画面の挙動を確かめる | Web の画面や操作が変わるとき |
| [implementation-review](codex/skills/implementation-review/SKILL.md) | 差分を Sol と Terra、高リスクなら Astra と Sol にレビューさせる | 動作や説明の意味が変わる変更の完了前 |
| [japanese-report](codex/skills/japanese-report/SKILL.md) | 前提・変更前後・確認結果を文章・表・図で伝える | 報告・進捗・質問を書くとき |

### リファクタリング用スキル

| 工程 | スキル | エージェント | できること |
| --- | --- | --- | --- |
| 1〜6 | codebase-cleanup-workflow | [Claude Code](claude/skills/codebase-cleanup-workflow/SKILL.md)・[Codex](codex/skills/codebase-cleanup-workflow/SKILL.md) | 6 工程を順に実施し、検証・レビュー・コミットを記録する |
| 1 | architecture-alignment-refactor | [Claude Code](claude/skills/architecture-alignment-refactor/SKILL.md)・[Codex](codex/skills/architecture-alignment-refactor/SKILL.md) | 既存の設計方針から外れた責務や依存を直す |
| 2 | overengineering-refactor | [Claude Code](claude/skills/overengineering-refactor/SKILL.md)・[Codex](codex/skills/overengineering-refactor/SKILL.md) | 過剰な抽象化や未使用コードを取り除く |
| 3 | code-structure-refactor | [Claude Code](claude/skills/code-structure-refactor/SKILL.md)・[Codex](codex/skills/code-structure-refactor/SKILL.md) | 責務の混在や重複を整理する |
| 4 | test-suite-refactor | [Claude Code](claude/skills/test-suite-refactor/SKILL.md)・[Codex](codex/skills/test-suite-refactor/SKILL.md) | 検出力を保ちながらテストを整理する |
| 5 | code-order-refactor | [Claude Code](claude/skills/code-order-refactor/SKILL.md)・[Codex](codex/skills/code-order-refactor/SKILL.md) | 挙動を保ちながら宣言を並べ替える |
| 6 | docs-align-with-code | [Claude Code](claude/skills/docs-align-with-code/SKILL.md)・[Codex](codex/skills/docs-align-with-code/SKILL.md) | 文書を現在の実装に合わせる |

### 指定して使うスキル

| スキル | エージェント | できること |
| --- | --- | --- |
| skills-preflight | [Claude Code](claude/skills/skills-preflight/SKILL.md)・[Codex](codex/skills/skills-preflight/SKILL.md) | コマンド・認証・リンクなど、スキルを使う前提を確認する |
| skills-update | [Claude Code](claude/skills/skills-update/SKILL.md)・[Codex](codex/skills/skills-update/SKILL.md) | スキル集を更新し、呼び出した環境のリンクを整えて導入状態を確認する |
| whats-next | [Claude Code](claude/skills/whats-next/SKILL.md)・[Codex](codex/skills/whats-next/SKILL.md) | 進捗から次の作業を一つ提案する |
| gh-todo | [Claude Code](claude/skills/gh-todo/SKILL.md)・[Codex](codex/skills/gh-todo/SKILL.md) | 自分が対応する GitHub の Issue・PR・メンションを一覧にする |

### 開発以外のスキル

| スキル | エージェント | できること |
| --- | --- | --- |
| rename-files-by-content | [Claude Code](claude/skills/rename-files-by-content/SKILL.md)・[Codex](codex/skills/rename-files-by-content/SKILL.md) | 内容に合わせてファイルを `YYYY-MM-DD_名前.拡張子` に改名する |

## 関連情報

| リンク | 参照できる内容 |
| --- | --- |
| [スキルの追加・変更ルール](AGENTS.md) | スキルの配置、呼び出し設定、変更時の確認手順。 |
| [両環境で共通の判断基準](references/) | レビューの採否・再レビュー、作業状態の絵文字、日本語での報告、改名などの基準。 |
| [セキュリティ監査スキル](https://github.com/nir-nmttg/security-audit-workflow) | Codex で監査結果を GitHub Issue にまとめ、判断が残った項目を Claude Code で再確認するスキル集。 |
| [README を設計判断の記録に使う例](https://gist.github.com/nir-nmttg/84d8e13fa9904cbfe56d05b1a7e90970) | ディレクトリごとの責務・設計意図・注意点を README に残し、後の作業に引き継ぐためのルール例。 |
| [MIT License](LICENSE) | 利用・改変・配布の条件を定めるライセンス本文。 |
