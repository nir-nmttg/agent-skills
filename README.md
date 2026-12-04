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
        パッシブスキルは、開発の状況に応じて自動で使われ、探索・設計から実装、テスト・レビュー、日本語での報告までを支える。
        アクティブスキルは、既存コードの整備、GitHub などの作業整理、書類の改名などでスキル名を指定して使う。
    }
    Claude["Claude Code"] --> Skills["agent-skills"]
    Codex["Codex"] --> Skills

    Skills --> Auto["パッシブスキル"]
    Skills --> Manual["アクティブスキル"]

    Auto --> Dev["開発スキル"]
    Manual --> Refactor["リファクタリングスキル"]
    Manual --> Tasks["補助スキル"]
    Manual --> Files["雑務スキル"]
```

| 開発での役割 | Claude Code | Codex |
| --- | --- | --- |
| コード探索・編集・ログ確認を委任 | Haiku（推論レベル `max`） | Luna（推論レベル `max`） |
| 設計・実装を独立レビュー | Claude と Codex の組み合わせ | Codex のモデル同士で完結 |

## ディレクトリ構成

| 変更するもの | 編集元 |
| --- | --- |
| 両製品の目的・手順・呼び出し区分 | [skills/](skills/) の各 `definition.md` |
| 一つのスキルで使う処理・資料 | `skills/<名前>/{scripts,references,assets}/` |
| 複数スキルで使う判断基準・処理 | [references/](references/)・[scripts/](scripts/) |
| 製品の配置・表示・実行手順・サブエージェント | [Claude Code](targets/claude-code/)・[Codex](targets/codex/) |

利用者に配る定義は [dist/](dist/) に生成して Git で追跡する。\
`dist/` には配布用ファイルだけを置き、個人用ファイルがある場合は移してから生成・導入する。\
利用時はメイン checkout の生成済みファイルをリンクし、実行記録は同じ checkout の `artifacts/<スキル名>/` に保存する。

## スキルを変更する

共通の手順は `skills/<名前>/definition.md` で編集する。\
製品に固有の手順は `targets/<製品>/skills/<名前>/execution.md`、引数・表示・許可ツールは同じ場所の `settings.toml` に書く。\
編集後は全体を展開した checkout で次を実行し、原稿と配布物を一緒にコミットする。

```bash
python3 scripts/build-skills.py --write
python3 scripts/build-skills.py --check
scripts/check-descriptions.sh
git diff --check
```

生成と照合には Python 3.11 以降を使う（`python3` が古い環境では、たとえば `python3.13` を指定する）。\
定義の項目と資材の配置は [作成・変更ルール](AGENTS.md) に従う。

配布先を追加するときは、[Claude Code](targets/claude-code/target.toml) や [Codex](targets/codex/target.toml) と同じ形式で、製品の識別子、コマンドの別名、配布形式、スキルとサブエージェントの導入先を登録する。\
`include_skills` で必要なスキルとその依存だけを選び、共通の本文で表せない実行手順をその製品の `execution.md` に追加する。

## はじめに

このリポジトリのメイン checkout のルートで実行し、両環境が読み込むユーザー用ディレクトリに定義をリンクする。

```bash
scripts/link-skills.sh
```

Claude Code は `/スキル名`、Codex は `$スキル名` で呼ぶ。\
導入後は Claude Code で `/skills-preflight`、Codex で `$skills-preflight` を実行する。 [Claude Code](dist/claude-code/skills/skills-preflight/SKILL.md) · [Codex](dist/codex/skills/skills-preflight/SKILL.md)

旧配置から移行する場合は、実行中の委任・レビューと、同じリンク先を変更するほかの導入操作を終え、メイン checkout を更新してから `scripts/link-skills.sh --all` を一度実行する。\
片方だけ使う場合は `--claude` または `--codex` を選ぶ。\
この checkout の旧配置を指すリンクを張り替え、中断時は同じコマンドを再実行する。\
sparse checkout の導入単位は製品全体とする。\
従来スキルを個別に展開していた環境では、利用する製品の `dist/` が一部だけだと、リンクを変更する前に停止する。\
Codex だけなら `git sparse-checkout add scripts dist/codex`、Claude Code だけなら `git sparse-checkout add scripts dist/claude-code`、両方なら `git sparse-checkout add scripts dist/codex dist/claude-code` を実行する。\
non-cone 形式を使っている場合はルートの管理ファイルも明示し、たとえば Codex 用には `git sparse-checkout add '/.agent-skills-root' '/.gitignore' '/scripts/' '/dist/targets.tsv' '/dist/codex/'` を実行する。\
Claude Code 用は `/dist/claude-code/` に置き換え、両方を使う場合は両方のディレクトリを指定する。\
両製品を使う場合は両方を張り替え、新しいセッションで導入を確認する。

`skills-update` は共有の checkout を更新し、呼び出した環境のリンクを整えて導入状態を確認する。\
両環境が同じ checkout をリンクしていれば、生成済みの本文を更新すると両方に反映される。\
両環境のリンク作成・整理と導入確認をまとめて行うには `bash scripts/update-skills.sh --all` を使う。\
両環境を更新する旧版の `/skills-update` から移行する場合は、変更のないメイン checkout の既定ブランチを先に `origin` の現行版まで fast-forward してから、新しい入口を使う。

### 1M コンテキストを設定する場合

ユーザー設定に 1M コンテキスト用の値を適用するには、導入コマンドに `--context-1m` を付ける。\
片方だけ設定する場合は `--claude` または `--codex` を併用する。

```bash
scripts/link-skills.sh --context-1m
```

このオプションには Python 3.11 以降が必要。\
Codex は `~/.codex/config.toml` でコンテキスト枠を 100 万トークン、自動圧縮のしきい値を 90 万トークンに設定する。\
Claude Code は `~/.claude/settings.json` で自動圧縮ウィンドウの既定値を 100 万トークンに設定する。\
実際に使える枠はモデルに依存し、Claude Code のモデル別設定や管理設定があれば優先される。

<details>
<summary>リンク先と使う機能ごとの前提</summary>

- `--claude` / `--codex` で片方だけをリンクできる。
- リンク先は Claude Code が `~/.claude/skills/`・`~/.claude/agents/`、Codex が `~/.agents/skills/`・`~/.codex/agents/`。
- `CLAUDE_CONFIG_DIR` を指定すると、Claude Code のリンクをその配下に置く。\
  `CODEX_HOME` を指定すると、Codex のサブエージェントのリンクをその配下に置く。\
  `--context-1m` を使う場合は、設定ファイルにもこれらの場所を使う。
- Git checkout では追跡済みの製品ファイル、アーカイブでは同梱の `files.txt` をもとに、配布物がそろっていることを確かめてリンクする。\
  同名のファイルや管理外のリンクは保つ。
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
| Python 3.11 以降 | `--context-1m` での設定、原稿からの配布物生成・照合 |
| `gh` のログイン | gh-todo、whats-next の PR 確認、CI のログ確認 |
| デスクトップアプリ | session-status-emoji |
| 組み込みブラウザ | ui-behavior-check |
| Python 3.9 以降 | rename-files-by-content、Codex の codebase-cleanup-workflow |
| macOS・Linux（WSL を含む） | Codex の delegate-implementation の worktree 補助と codebase-cleanup-workflow |
| 未コミットの変更がない Git 作業ツリー | codebase-cleanup-workflow |
| `git sparse-checkout check-rules` | 一部のディレクトリだけを展開したスキル集での単独更新 |

</details>

## スキルを探す

Claude Code は `/スキル名`、Codex は `$スキル名` で呼ぶ。

### パッシブスキル

作業の内容や段階に応じて、エージェントが使うスキルを選ぶ。

#### 開発スキル

| スキル | エージェント | できること | 使う場面 |
| --- | --- | --- | --- |
| session-status-emoji | [Claude Code](dist/claude-code/skills/session-status-emoji/SKILL.md)・[Codex](dist/codex/skills/session-status-emoji/SKILL.md) | セッション名やチャット名に作業段階を表示する。 | デスクトップでの初回・段階変更・ターン終了 |
| delegate-exploration | [Claude Code](dist/claude-code/skills/delegate-exploration/SKILL.md)・[Codex](dist/codex/skills/delegate-exploration/SKILL.md) | コードの定義・呼び出し元・既存パターンの探索を任せる。 | 検索範囲が広いとき |
| plan-review | [Claude Code](dist/claude-code/skills/plan-review/SKILL.md)・[Codex](dist/codex/skills/plan-review/SKILL.md) | 設計案の要件・前提・確認方法を独立してレビューする。 | 設計判断を含む計画の提示前・実装前 |
| delegate-implementation | [Claude Code](dist/claude-code/skills/delegate-implementation/SKILL.md)・[Codex](dist/codex/skills/delegate-implementation/SKILL.md) | コードや文書の編集を任せる。 | 要件と確認方法が明確な編集 |
| delegate-verification | [Claude Code](dist/claude-code/skills/delegate-verification/SKILL.md)・[Codex](dist/codex/skills/delegate-verification/SKILL.md) | テスト・lint・CI 出力の確認を任せる。 | 長い出力や失敗の切り分け |
| architecture-alignment-review | [Claude Code](dist/claude-code/skills/architecture-alignment-review/SKILL.md)・[Codex](dist/codex/skills/architecture-alignment-review/SKILL.md) | 差分の配置・責務・依存が既存設計に沿うか確認する。 | 構造上の判断を含む変更のテスト後 |
| ui-behavior-check | [Claude Code](dist/claude-code/skills/ui-behavior-check/SKILL.md)・[Codex](dist/codex/skills/ui-behavior-check/SKILL.md) | ブラウザで画面の表示や操作を確かめる。 | Web アプリの画面や操作が変わるとき |
| implementation-review | [Claude Code](dist/claude-code/skills/implementation-review/SKILL.md)・[Codex](dist/codex/skills/implementation-review/SKILL.md) | 差分の不具合や回帰を独立してレビューする。 | 動作や説明の意味が変わる変更の完了報告・コミット・PR の前 |
| japanese-report | [Claude Code](dist/claude-code/skills/japanese-report/SKILL.md)・[Codex](dist/codex/skills/japanese-report/SKILL.md) | 前提・変更前後・確認結果を日本語で伝える。 | 報告・進捗・質問を書くとき |

### アクティブスキル

行いたい作業に合わせて、スキル名を指定して呼び出す。

#### リファクタリングスキル

| 工程 | スキル | エージェント | できること |
| --- | --- | --- | --- |
| 1〜6 | codebase-cleanup-workflow | [Claude Code](dist/claude-code/skills/codebase-cleanup-workflow/SKILL.md)・[Codex](dist/codex/skills/codebase-cleanup-workflow/SKILL.md) | 6 工程を順に実施し、検証・レビュー・コミットを記録する |
| 1 | architecture-alignment-refactor | [Claude Code](dist/claude-code/skills/architecture-alignment-refactor/SKILL.md)・[Codex](dist/codex/skills/architecture-alignment-refactor/SKILL.md) | 既存の設計方針から外れた責務や依存を直す |
| 2 | overengineering-refactor | [Claude Code](dist/claude-code/skills/overengineering-refactor/SKILL.md)・[Codex](dist/codex/skills/overengineering-refactor/SKILL.md) | 過剰な抽象化や未使用コードを取り除く |
| 3 | code-structure-refactor | [Claude Code](dist/claude-code/skills/code-structure-refactor/SKILL.md)・[Codex](dist/codex/skills/code-structure-refactor/SKILL.md) | 責務の混在や重複を整理する |
| 4 | test-suite-refactor | [Claude Code](dist/claude-code/skills/test-suite-refactor/SKILL.md)・[Codex](dist/codex/skills/test-suite-refactor/SKILL.md) | 検出力を保ちながらテストを整理する |
| 5 | code-order-refactor | [Claude Code](dist/claude-code/skills/code-order-refactor/SKILL.md)・[Codex](dist/codex/skills/code-order-refactor/SKILL.md) | 挙動を保ちながら宣言を並べ替える |
| 6 | docs-align-with-code | [Claude Code](dist/claude-code/skills/docs-align-with-code/SKILL.md)・[Codex](dist/codex/skills/docs-align-with-code/SKILL.md) | 文書を現在の実装に合わせる |

#### 補助スキル

| スキル | エージェント | できること |
| --- | --- | --- |
| skills-preflight | [Claude Code](dist/claude-code/skills/skills-preflight/SKILL.md)・[Codex](dist/codex/skills/skills-preflight/SKILL.md) | コマンド・認証・リンクなど、スキルを使う前提を確認する |
| skills-update | [Claude Code](dist/claude-code/skills/skills-update/SKILL.md)・[Codex](dist/codex/skills/skills-update/SKILL.md) | スキル集を更新し、呼び出した環境のリンクを整えて導入状態を確認する |
| whats-next | [Claude Code](dist/claude-code/skills/whats-next/SKILL.md)・[Codex](dist/codex/skills/whats-next/SKILL.md) | 進捗から次の作業を一つ提案する |
| gh-todo | [Claude Code](dist/claude-code/skills/gh-todo/SKILL.md)・[Codex](dist/codex/skills/gh-todo/SKILL.md) | 自分が対応する GitHub の Issue・PR・メンションを一覧にする |

#### 雑務スキル

| スキル | エージェント | できること |
| --- | --- | --- |
| rename-files-by-content | [Claude Code](dist/claude-code/skills/rename-files-by-content/SKILL.md)・[Codex](dist/codex/skills/rename-files-by-content/SKILL.md) | 内容に合わせてファイルを `YYYY-MM-DD_名前.拡張子` に改名する |

<details>
<summary>旧スキル名からの移行</summary>

手動呼び出しや外部設定で旧名を使っている場合は、新名に置き換える。

| Claude Code の旧名 | Codex の旧名 | 統一名 |
| --- | --- | --- |
| haiku-explore | luna-explore | delegate-exploration |
| haiku-implementation | luna-implementation | delegate-implementation |
| haiku-check | luna-check | delegate-verification |
| plan-cross-review | plan-review | plan-review |
| architecture-alignment-cross-review | architecture-alignment-review | architecture-alignment-review |
| implementation-cross-review | implementation-review | implementation-review |

</details>

## 関連情報

| リンク | 参照できる内容 |
| --- | --- |
| [スキルの追加・変更ルール](AGENTS.md) | スキルの配置、呼び出し設定、変更時の確認手順。 |
| [両環境で共通の判断基準](references/) | 複数のスキルで使うレビュー・リファクタリング・PR の基準。 |
| [セキュリティ監査スキル](https://github.com/nir-nmttg/security-audit-workflow) | Codex で監査結果を GitHub Issue にまとめ、判断が残った項目を Claude Code で再確認するスキル集。 |
| [README を設計判断の記録に使う例](https://gist.github.com/nir-nmttg/84d8e13fa9904cbfe56d05b1a7e90970) | ディレクトリごとの責務・設計意図・注意点を README に残し、後の作業に引き継ぐためのルール例。 |
| [MIT License](LICENSE) | 利用・改変・配布の条件を定めるライセンス本文。 |
