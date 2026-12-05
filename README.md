# agent-skills

Claude Code・Codex・Antigravity で使える汎用スキル集。

## できること

```mermaid
flowchart LR
    accTitle: Claude Code・Codex・Antigravity でできること
    accDescr {
        agent-skills は Claude Code・Codex・Antigravity に対応する。
        パッシブスキルの開発系は、開発の状況に応じて自動で使われ、探索・設計から実装、テスト・レビュー、日本語での報告までを支える。
        アクティブスキルは名前を指定して使う。
        リファクタリング系は既存コードの整備、導入系はスキル集の導入確認や更新、設定系はレビュー担当の設定などに使う。
        補助系は次の作業の提案や GitHub の対応項目の確認、雑務系は書類の改名などに使う。
    }
    Claude["Claude Code"] --> Skills["agent-skills"]
    Codex["Codex"] --> Skills
    Antigravity["Antigravity"] --> Skills

    Skills --> Auto["パッシブスキル"]
    Skills --> Manual["アクティブスキル"]

    Auto --> Dev["開発系"]
    Manual --> Refactor["リファクタリング系"]
    Manual --> Setup["導入系"]
    Manual --> Settings["設定系"]
    Manual --> Tasks["補助系"]
    Manual --> Files["雑務系"]
```

| 開発での役割 | Claude Code | Codex | Antigravity |
| --- | --- | --- | --- |
| 探索・編集・確認の委任 | Haiku（推論レベル `max`） | Luna（推論レベル `max`） | Hydrogen（Root と同じ推論レベル） |
| 設計レビュー（既定） | Fable | Astra | Carbon |
| 実装・設計適合レビュー（既定） | Opus | Sol | Neon |

## 導入と更新

### 導入する

メイン checkout のルートで実行すると、Claude Code と Codex にスキルとサブエージェントをリンクする。\
Antigravity への導入や製品ごとの指定は、下の「導入オプション」を使う。

```bash
scripts/link-skills.sh
```

### 確認・更新する

| やりたいこと | Claude Code | Codex | Antigravity |
| --- | --- | --- | --- |
| 導入直後に動作を確認する | `/skills-preflight` | `$skills-preflight` | `/skills-preflight` |
| 導入済みのスキルを更新する | `/skills-update` | `$skills-update` | `/skills-update` |

実行中の委任やレビューを終えてから更新する。

<details>
<summary>すべての環境をまとめて更新する</summary>

同じ checkout にリンクしている各環境には、配布物の更新がそのまま反映される。\
全製品のリンクを整え、導入状態をまとめて確認する場合は次を実行する。

```bash
bash scripts/update-skills.sh --all
```

</details>

### 導入オプション

<details>
<summary>導入する製品を選ぶ</summary>

| 導入先 | コマンド |
| --- | --- |
| Claude Code | `scripts/link-skills.sh --claude` |
| Codex | `scripts/link-skills.sh --codex` |
| Antigravity | `scripts/link-skills.sh --antigravity` |
| 全製品 | `scripts/link-skills.sh --all` |

</details>

<details>
<summary>一部だけチェックアウトしている</summary>

sparse checkout では、導入前に利用する製品の配布物を丸ごと展開する。\
旧 2 製品版から初めて更新する環境で `flock` と `lockf` の両方がない場合は、`--claude` または `--codex` を指定して更新し、もう一方のリンクも必要に応じて整える。

| 導入先 | コマンド |
| --- | --- |
| Claude Code | `git sparse-checkout add scripts dist/claude-code` |
| Codex | `git sparse-checkout add scripts dist/codex` |
| Antigravity | `git sparse-checkout add scripts dist/antigravity` |
| Claude Code と Codex | `git sparse-checkout add scripts dist/codex dist/claude-code` |

non-cone 形式では、ルートの管理ファイルも指定する。\
次は Codex 用の例で、末尾には使う製品の配布ディレクトリを指定する。

```bash
git sparse-checkout add '/.agent-skills-root' '/.gitignore' '/scripts/' '/dist/targets.tsv' '/dist/codex/'
```

</details>

<details>
<summary>スキルとサブエージェントのリンク先を確認する</summary>

| 環境 | スキル | サブエージェント | 共通ルール |
| --- | --- | --- | --- |
| Claude Code | `~/.claude/skills/` | `~/.claude/agents/` | `~/.claude/rules/agent-skills.md` |
| Codex | `~/.agents/skills/` | `~/.codex/agents/` | `~/.codex/AGENTS.md`（既存ファイルがある場合は `--rules` でマーカー区間を更新） |
| Antigravity | `~/.gemini/config/skills/` | `~/.gemini/config/agents/` | `~/.gemini/config/rules/agent-skills.md` |

- `CLAUDE_CONFIG_DIR` は Claude Code のスキル・サブエージェント・共通ルールのリンク先を指定する。\
  `CODEX_HOME` は Codex のサブエージェント・共通ルール（`AGENTS.md`）の配置先を指定する。\
  既存の `~/.codex/AGENTS.md` がある場合は `--rules` を付けて実行するとマーカー区間だけを追記・更新する。\
  `--context-1m` を使う場合は、設定ファイルも指定したディレクトリに置く。
- Git checkout では追跡済みの製品ファイル、アーカイブでは同梱の `files.txt` をもとに、配布物が揃っていることを確かめてリンクする。\
  同名のファイルや管理外のリンクはそのまま保つ。
- スキルの追加・改名・削除後は再実行する。\
  反映されなければ、新しいセッションを始めるか Codex を再起動する。\
  Antigravity CLI のスキル一覧は `/skills reload` でも更新できる。

</details>

### 設定と前提

<details>
<summary>Antigravity のモデルを設定する</summary>

Antigravity の Root にはセッションで選んだモデル（Neon、Carbon など）を使う。\
アプリの標準 Orchestrator では **Settings → Models → Orchestrator Settings** で Planner を選び、Executor の Hydrogen と推論レベルを揃える。\
CLI v1.5.14 以降では `/model` の Orchestrator で設定できる。\
[公式の CLI 導入手順](https://antigravity.google/docs/getting-started) に従って Google AI Ultra の個人アカウントでログインし、`agy models` で提供モデルを確認する。

</details>

<details>
<summary>1M コンテキストを設定する</summary>

Python 3.11 以降が使える環境で実行する。\
片方だけ設定する場合は `--claude` または `--codex` を併用する。

```bash
scripts/link-skills.sh --context-1m
```

| 環境 | 設定ファイル | 設定値 |
| --- | --- | --- |
| Claude Code | `~/.claude/settings.json` | 自動圧縮ウィンドウの既定値は 100 万トークン |
| Codex | `~/.codex/config.toml` | コンテキスト枠は 100 万トークン、自動圧縮のしきい値は 90 万トークン |

実際に使える枠はモデルに依存し、Claude Code のモデル別設定や管理設定があれば優先される。

</details>

<details>
<summary>使う機能ごとの前提を確認する</summary>

#### 自動のレビュー・委任で使う前提

| 前提 | 使う場面 |
| --- | --- |
| Astra・Sol・Terra・Luna を指定できるサブエージェント | Codex の通常レビューと探索・実装・確認の委任 |
| Google AI Ultra とログイン済みの `agy` | Antigravity の Neon・Hydrogen・Carbon の利用 |
| Fable・Opus を利用できる Claude Code | Claude Code の通常レビュー |
| `perl`・`jq` | Claude Code の Haiku への実装委任（`guard.sh`・`locked.sh`） |
| Git と Python 3.9 以降 | 3 製品のレビュー、実装・確認の委任、一括整備 |
| メインセッションが auto モードであること | Claude Code で実装を Haiku に委任するとき |

#### スキル固有の前提

| 前提 | 使う場面 |
| --- | --- |
| 追加する担当の CLI・認証 | Omni レビューの接続確認と実行（他製品から使う GPT は Codex CLI、Carbon・Neon は `agy`、他製品から使う Fable・Opus は Claude Code CLI） |
| Python 3.11 以降 | `--context-1m` での設定、原稿からの配布物生成・照合 |
| `gh` のログイン | gh-todo、whats-next の PR 確認、CI のログ確認 |
| 現在の会話名を読み書きできるデスクトップ環境 | session-status-emoji |
| 操作可能なブラウザ（Antigravity CLI は Chrome） | ui-behavior-check |
| Python 3.9 以降 | rename-files-by-content、`--rules` でのルール同期 |
| macOS・Linux（WSL を含む） | 3 製品の delegate-implementation の worktree 補助と codebase-cleanup-workflow |
| 未コミットの変更がない Git 作業ツリー | codebase-cleanup-workflow |
| `git sparse-checkout check-rules` | 一部のディレクトリだけを展開したスキル集での単独更新 |

</details>

## パッシブスキル

作業の内容や段階に応じて、エージェントが使うスキルを選ぶ。

### 開発系

| スキル | エージェント | できること | 使う場面 |
| --- | --- | --- | --- |
| session-status-emoji | [Claude Code](dist/claude-code/skills/session-status-emoji/SKILL.md)・[Codex](dist/codex/skills/session-status-emoji/SKILL.md)・[Antigravity](dist/antigravity/skills/session-status-emoji/SKILL.md) | セッション名やチャット名に作業段階を表示する | デスクトップでの初回・段階変更・ターン終了 |
| delegate-exploration | [Claude Code](dist/claude-code/skills/delegate-exploration/SKILL.md)・[Codex](dist/codex/skills/delegate-exploration/SKILL.md)・[Antigravity](dist/antigravity/skills/delegate-exploration/SKILL.md) | コードの定義・呼び出し元・既存パターンの探索を任せる | 検索範囲が広いとき |
| plan-review | [Claude Code](dist/claude-code/skills/plan-review/SKILL.md)・[Codex](dist/codex/skills/plan-review/SKILL.md)・[Antigravity](dist/antigravity/skills/plan-review/SKILL.md) | 設計案の要件・前提・確認方法を独立してレビューする | 設計判断を含む計画の提示前・実装前 |
| delegate-implementation | [Claude Code](dist/claude-code/skills/delegate-implementation/SKILL.md)・[Codex](dist/codex/skills/delegate-implementation/SKILL.md)・[Antigravity](dist/antigravity/skills/delegate-implementation/SKILL.md) | コードや文書の編集を任せる | 要件と確認方法が明確な編集 |
| delegate-verification | [Claude Code](dist/claude-code/skills/delegate-verification/SKILL.md)・[Codex](dist/codex/skills/delegate-verification/SKILL.md)・[Antigravity](dist/antigravity/skills/delegate-verification/SKILL.md) | テスト・lint・CI 出力の確認を任せる | テストの実行、長い出力や失敗の切り分け |
| architecture-alignment-review | [Claude Code](dist/claude-code/skills/architecture-alignment-review/SKILL.md)・[Codex](dist/codex/skills/architecture-alignment-review/SKILL.md)・[Antigravity](dist/antigravity/skills/architecture-alignment-review/SKILL.md) | 差分の配置・責務・依存が既存設計に沿うか確認する | 構造上の判断を含む変更のテスト後 |
| ui-behavior-check | [Claude Code](dist/claude-code/skills/ui-behavior-check/SKILL.md)・[Codex](dist/codex/skills/ui-behavior-check/SKILL.md)・[Antigravity](dist/antigravity/skills/ui-behavior-check/SKILL.md) | ブラウザで画面の表示や操作を確かめる | Web アプリの画面や操作が変わるとき |
| implementation-review | [Claude Code](dist/claude-code/skills/implementation-review/SKILL.md)・[Codex](dist/codex/skills/implementation-review/SKILL.md)・[Antigravity](dist/antigravity/skills/implementation-review/SKILL.md) | 設定した担当が差分を独立して読み、不具合や回帰を確認する | 動作や説明の意味が変わる変更の完了報告・コミット・PR の前 |
| japanese-report | [Claude Code](dist/claude-code/skills/japanese-report/SKILL.md)・[Codex](dist/codex/skills/japanese-report/SKILL.md)・[Antigravity](dist/antigravity/skills/japanese-report/SKILL.md) | 前提・変更前後・確認結果を日本語で伝える | 報告・進捗・質問を書くとき |

## アクティブスキル

使いたいスキルを選び、Claude Code・Antigravity では `/スキル名`、Codex では `$スキル名` で呼び出す。

### リファクタリング系

| 工程 | スキル | エージェント | できること |
| --- | --- | --- | --- |
| 1〜6 | codebase-cleanup-workflow | [Claude Code](dist/claude-code/skills/codebase-cleanup-workflow/SKILL.md)・[Codex](dist/codex/skills/codebase-cleanup-workflow/SKILL.md)・[Antigravity](dist/antigravity/skills/codebase-cleanup-workflow/SKILL.md) | 6 工程を順に実施し、検証・レビュー・コミットを記録する |
| 1 | architecture-alignment-refactor | [Claude Code](dist/claude-code/skills/architecture-alignment-refactor/SKILL.md)・[Codex](dist/codex/skills/architecture-alignment-refactor/SKILL.md)・[Antigravity](dist/antigravity/skills/architecture-alignment-refactor/SKILL.md) | 既存の設計方針から外れた責務や依存を直す |
| 2 | overengineering-refactor | [Claude Code](dist/claude-code/skills/overengineering-refactor/SKILL.md)・[Codex](dist/codex/skills/overengineering-refactor/SKILL.md)・[Antigravity](dist/antigravity/skills/overengineering-refactor/SKILL.md) | 過剰な抽象化や未使用コードを取り除く |
| 3 | code-structure-refactor | [Claude Code](dist/claude-code/skills/code-structure-refactor/SKILL.md)・[Codex](dist/codex/skills/code-structure-refactor/SKILL.md)・[Antigravity](dist/antigravity/skills/code-structure-refactor/SKILL.md) | 責務の混在や重複を整理する |
| 4 | test-suite-refactor | [Claude Code](dist/claude-code/skills/test-suite-refactor/SKILL.md)・[Codex](dist/codex/skills/test-suite-refactor/SKILL.md)・[Antigravity](dist/antigravity/skills/test-suite-refactor/SKILL.md) | 検出力を保ちながらテストを整理する |
| 5 | code-order-refactor | [Claude Code](dist/claude-code/skills/code-order-refactor/SKILL.md)・[Codex](dist/codex/skills/code-order-refactor/SKILL.md)・[Antigravity](dist/antigravity/skills/code-order-refactor/SKILL.md) | 挙動を保ちながら宣言を並べ替える |
| 6 | docs-align-with-code | [Claude Code](dist/claude-code/skills/docs-align-with-code/SKILL.md)・[Codex](dist/codex/skills/docs-align-with-code/SKILL.md)・[Antigravity](dist/antigravity/skills/docs-align-with-code/SKILL.md) | 文書を現在の実装に合わせる |

### 導入系

| スキル | エージェント | できること |
| --- | --- | --- |
| skills-preflight | [Claude Code](dist/claude-code/skills/skills-preflight/SKILL.md)・[Codex](dist/codex/skills/skills-preflight/SKILL.md)・[Antigravity](dist/antigravity/skills/skills-preflight/SKILL.md) | コマンド・認証・リンクなど、スキルを使う前提を確認する |
| skills-update | [Claude Code](dist/claude-code/skills/skills-update/SKILL.md)・[Codex](dist/codex/skills/skills-update/SKILL.md)・[Antigravity](dist/antigravity/skills/skills-update/SKILL.md) | スキル集を更新し、呼び出した環境のリンクを整えて導入状態を確認する |

### 設定系

| スキル | エージェント | できること |
| --- | --- | --- |
| omni-review-config | [Claude Code](dist/claude-code/skills/omni-review-config/SKILL.md)・[Codex](dist/codex/skills/omni-review-config/SKILL.md)・[Antigravity](dist/antigravity/skills/omni-review-config/SKILL.md) | 使えるモデルを確認し、今後の設計・差分レビューの担当を保存する |

<details>
<summary>複数モデルでレビューする</summary>

既定のレビュー担当は [できること](#できること) の表のとおりで、製品ごとに 1 人がレビューする。\
レビューの推論レベルはどの環境でも Root に合わせ、対象モデルの上限を超える場合だけそのモデルの上限で実行する。\
複数モデルを使うには、Claude Code・Antigravity では `/omni-review-config`、Codex では `$omni-review-config` を実行し、接続を確認できた担当から設計用と差分用の組み合わせを選ぶ。\
設定は `${XDG_CONFIG_HOME:-~/.config}/agent-skills/reviews/<製品>.json` に保存され、別のリポジトリや新しいチャットでも、自動・明示のレビューと一括整備の両方に適用される。\
担当の変更や 1 人に戻す操作も同じスキルで行う。

</details>

### 補助系

| スキル | エージェント | できること |
| --- | --- | --- |
| whats-next | [Claude Code](dist/claude-code/skills/whats-next/SKILL.md)・[Codex](dist/codex/skills/whats-next/SKILL.md)・[Antigravity](dist/antigravity/skills/whats-next/SKILL.md) | 進捗から次の作業を一つ提案する |
| gh-todo | [Claude Code](dist/claude-code/skills/gh-todo/SKILL.md)・[Codex](dist/codex/skills/gh-todo/SKILL.md)・[Antigravity](dist/antigravity/skills/gh-todo/SKILL.md) | 自分が対応する GitHub の Issue・PR・メンションを一覧にする |

### 雑務系

| スキル | エージェント | できること |
| --- | --- | --- |
| rename-files-by-content | [Claude Code](dist/claude-code/skills/rename-files-by-content/SKILL.md)・[Codex](dist/codex/skills/rename-files-by-content/SKILL.md)・[Antigravity](dist/antigravity/skills/rename-files-by-content/SKILL.md) | 内容に合わせてファイルを `YYYY-MM-DD_名前.拡張子` に改名する |

## スキルを変更する

### 編集元を選ぶ

```mermaid
flowchart LR
    accTitle: 原稿からスキルを導入するまで
    accDescr {
        共通の原稿と製品別の定義から dist/ に配布物を生成する。
        3 製品は、メイン checkout の配布物へのリンクからスキルを読み込む。
    }
    Common["skills/ などの共通原稿・資料"] --> Dist["dist/ に配布物を生成"]
    Targets["targets/ の製品別定義"] --> Dist
    Dist -->|"リンク"| Agents["Claude Code・Codex・Antigravity"]
```

| 変更するもの | 編集元 |
| --- | --- |
| 各製品に共通の目的・手順・呼び出し区分 | [skills/](skills/) の各 `definition.md` |
| 一つのスキルで使う処理・資料 | `skills/<名前>/{scripts,references,assets}/` |
| 複数スキルで使う判断基準・処理 | [references/](references/)・[scripts/](scripts/) |
| パッシブスキル発動ルール | [rules/passive-skills.md](rules/passive-skills.md) |
| 製品固有のスキル実行手順 | `targets/<製品>/skills/<名前>/execution.md` |
| 製品固有の引数・表示・許可ツール | `targets/<製品>/skills/<名前>/settings.toml` |
| 製品の配置・サブエージェント | [Claude Code](targets/claude-code/)・[Codex](targets/codex/)・[Antigravity](targets/antigravity/) |

定義の項目と資材の配置は [作成・変更ルール](AGENTS.md) を参照する。

<details>
<summary>配布物と実行記録の扱い</summary>

[dist/](dist/) の配布物は Git で追跡する。\
実行記録はメイン checkout の `artifacts/<スキル名>/<製品>/`（製品に依らないスキルは `artifacts/<スキル名>/`）に保存する。

</details>

### 配布物を生成・確認する

全体を展開した checkout で Python 3.11 以降を使って実行する。\
`python3` が古い場合は、たとえば `python3.13` に置き換える。

`dist/` に個人用ファイルを置いている場合は、別の場所に移してから生成・導入する。

```bash
python3 scripts/build-skills.py --write
python3 scripts/build-skills.py --check
scripts/check-descriptions.sh
python3 -B -m unittest discover -s scripts/tests -v
git diff --check
```

確認が通ったら、原稿と配布物を一緒にコミットする。

<details>
<summary>配布先を追加する</summary>

[Claude Code](targets/claude-code/target.toml) や [Codex](targets/codex/target.toml) と同じ形式で、製品の識別子、コマンドの別名、表示名（`display_name`）、配布形式、スキル・サブエージェント・共通ルール（`[rules]`）の導入先、必要に応じて `host_execution_note` を登録する。\
`include_skills` で必要なスキルとその依存だけを選び、共通の本文で表せない実行手順をその製品の `execution.md` に追加する。

</details>

## 関連情報

| 知りたいこと | 参照先 |
| --- | --- |
| 配置・呼び出し設定・変更時の確認 | [スキルの追加・変更ルール](AGENTS.md) |
| 各環境のレビュー・リファクタリング・PR の判断基準 | [共通の判断基準](references/) |
| Codex で監査結果を GitHub Issue にまとめ、判断が残った項目を Claude Code で再確認する手順 | [セキュリティ監査スキル](https://github.com/nir-nmttg/security-audit-workflow) |
| ディレクトリの責務・設計意図・注意点を README に残す方法 | [README を設計判断の記録に使う例](https://gist.github.com/nir-nmttg/84d8e13fa9904cbfe56d05b1a7e90970) |
| 利用・改変・配布の条件 | [MIT License](LICENSE) |
