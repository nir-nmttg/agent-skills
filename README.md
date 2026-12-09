# agent-skills

Claude Code・Codex・Antigravity に、役割分担と品質ゲートを組み込む汎用スキル集。

| 特徴 | 内容 |
| --- | --- |
| **3 製品で共通の開発体験** | Claude Code・Codex・Antigravity に同じスキル体系と発動ルールを配置し、どの環境でも同じ流れで開発できる |
| **分業と品質ゲート** | 設計・判断は Root、広い探索・編集・検証はサブエージェントが担い、節目ごとにレビューや画面確認を挟む |
| **複数モデルの並列レビュー** | 導入時にログイン済みの Claude・GPT・Gemini CLI を自動検出し、独立した並列レビューを構成する |

## 導入後の開発フロー

```mermaid
flowchart TD
    accTitle: agent-skills 導入後の開発フロー（複数モデル並列レビュー構成）
    accDescr {
        調査・設計では、広い探索を委任して Root が計画を作成し、review-plan で Opus・Sol・Neon（Root が上位モデルのときは Fable・Astra・Carbon）が同じ入力を並列レビューして Root が突合・判断する。
        設計レビューの指摘対応で修正箇所の再確認が必要な場合は followup-reviewer（Root 同モデル 1 体）でフォローアップレビューを行い、全体見直しが必要な場合は計画を作り直して再度並列レビューする。
        実装・検証では、条件に合う編集とテストを各製品のサブエージェントへ委任する。
        品質ゲートでは、Web UI 変更があれば verify-web-ui を通し、通過後または該当なしの場合に Root が実装レビューの要否と種別を判断する。
        初回または全体見直しでは review-changes で Opus・Sol・Neon が不具合・回帰と設計整合を 1 回で並列レビューし、指摘修正・検証後に修正箇所の再確認が必要な場合は followup-reviewer（Root 同モデル 1 体）でフォローアップレビューを行い、Root が突合・判断する。
        再レビュー条件に該当しない場合や上限に達した場合は残った指摘を報告して区切り、依頼に応じてコミット・PR を作成し、report-in-japanese で完了報告する。
    }

    Start(["依頼を受け取る"])

    subgraph Phase1["① 調査・設計"]
        Explore["広い探索を委任: delegate-exploration（該当時）"]
        Plan["Root が設計・計画を作成"]
        subgraph PlanReview["設計レビュー: review-plan（通常は主力モデル並列 / Root が上位モデル時は Fable・Astra・Carbon）"]
            PR1["Opus / Fable（Claude）"]
            PR2["Sol / Astra（GPT）"]
            PR3["Neon / Carbon（Gemini）"]
        end
        PlanJudge{"Root が指摘を突合・判断"}
        PlanFollowup["フォローアップレビュー: followup-reviewer（修正箇所の確認 / Root 同モデル 1 体）"]
        Explore --> Plan
        Plan --> PR1
        Plan --> PR2
        Plan --> PR3
        PR1 --> PlanJudge
        PR2 --> PlanJudge
        PR3 --> PlanJudge
        PlanJudge -- "全体見直し" --> Plan
        PlanJudge -- "設計修正・再確認" --> PlanFollowup
        PlanFollowup --> PlanJudge
    end

    subgraph Phase2["② 実装・検証"]
        Impl["編集を委任: delegate-implementation（該当時）"]
        Verify["テスト・lint を委任: delegate-verification（該当時）"]
        Impl --> Verify
    end

    subgraph Phase3["③ 品質ゲート（該当するものをすべて実行）"]
        GateUI{"画面確認: verify-web-ui（Web UI 変更）"}
        ChangesRoute{"実装レビュー要否・種別（Root 判断）"}
        subgraph ChangesReview["実装・設計適合レビュー: review-changes（意味・構造が変わる差分 / 並列実行）"]
            CR1["Opus（Claude）"]
            CR2["Sol（GPT）"]
            CR3["Neon（Gemini）"]
        end
        ChangesFollowup["フォローアップレビュー: followup-reviewer（修正箇所の確認 / Root 同モデル 1 体）"]
        ChangesJudge{"Root が指摘を突合・判断"}
        GateUI -- "OK / 該当なし" --> ChangesRoute
        ChangesRoute -- "初回・全体見直し" --> CR1
        ChangesRoute -- "初回・全体見直し" --> CR2
        ChangesRoute -- "初回・全体見直し" --> CR3
        ChangesRoute -- "修正箇所の再確認（修正・検証後）" --> ChangesFollowup
        CR1 --> ChangesJudge
        CR2 --> ChangesJudge
        CR3 --> ChangesJudge
        ChangesFollowup --> ChangesJudge
    end

    Commit["コミット / PR（依頼時）"]
    Done(["完了報告: report-in-japanese"])

    Start --> Explore
    Plan -- "該当なし" --> Impl
    PlanJudge -- "OK / 再レビュー不要" --> Impl
    Verify --> GateUI
    GateUI -- "修正" --> Impl
    ChangesRoute -- "実装レビュー不要" --> Commit
    ChangesJudge -- "修正" --> Impl
    ChangesJudge -- "OK / 再レビュー不要" --> Commit
    Commit --> Done
```

図の 3 モデル並列レビューはログイン済み CLI が揃った環境の構成例（外部 CLI 未ログイン時は各製品の既定 1 体で完結）。\
設計レビューでは、Root が上位モデル（Fable・Astra・Carbon）のセッションのときのみ各社担当が自動で上位モデルへ切り替わる（設定ファイルには保存しない）。\
修正箇所の再確認（フォローアップレビュー）は Root と同モデル・同推論レベルのサブエージェント 1 体（`followup-reviewer`）で行い、要否・上限は [再レビューの要否と範囲](references/review-followup.md) に従う。\
パッシブスキルは明示的な省略指示や非対話ワーカー実行時には自動発動しない（詳しい条件は [パッシブスキル](#パッシブスキル) を参照）。

| 役割 | Claude Code | Codex | Antigravity |
| --- | --- | --- | --- |
| 設計・判断・進行（Root） | セッション選択モデル | セッション選択モデル | セッション選択モデル |
| 探索・編集・確認の委任 | Haiku（`max`） | Luna（`max`） | カスタムサブエージェント（探索・確認 `flash` / 実装 `pro`） |
| 設計レビュー（既定） | Opus | Sol | Neon |
| 設計レビュー（Root が上位モデル時） | Fable | Astra | Carbon |
| 実装・設計適合レビュー（既定） | Opus | Sol | Neon |
| フォローアップレビュー（修正箇所の確認） | Root 同モデル 1 体（`followup-reviewer`） | Root 同モデル 1 体（`followup-reviewer`） | Root 同モデル 1 体（`followup-reviewer`） |

| レビュー方針 | 構成 | 設定・変更 |
| --- | --- | --- |
| **複数モデル並列（自動・推奨）** | ログイン済み外部 CLI（Claude・Codex・`agy`）を並列起動して同じ入力を独立レビュー | 導入・更新時に `${XDG_CONFIG_HOME:-~/.config}/agent-skills/reviews/<製品>.json` へ自動保存。手動調整・再検出・単体復帰は `configure-reviews` |
| **自製品完結** | 上の表のとおり設計用・実装用それぞれの既定 1 体のみで完結 | 外部 CLI 未ログイン時の既定。単体へ戻す場合は `configure-reviews` の `reset` |

<details>
<summary>推論レベルとタイムアウトの決まり方</summary>

通常レビューの推論レベルは、Root の系統と推論レベルを共通の内部ティア（`T1`〜`T6`）へ変換したうえで [scripts/review_providers.py](scripts/review_providers.py) の対応表から各担当ごとに決める（対応表の上限を超える場合は上限へ丸め、Carbon・Neon は `agy models` 欠損時に利用可能な既知モデルがあれば上位優先で代替する）。\
外部 CLI のタイムアウトは内部ティアごとに一律とする（Carbon Root / Neon Root 列の `—` はセッションで選択できる推論レベルとして該当ティアへの入力がないことを表し、Neon Root 列は Carbon 以外の Gemini および Antigravity でのモデル未指定時にも適用する）。

| 内部ティア | Codex・Claude Root | Carbon Root / Neon Root | Carbon / Neon Review | Fable・Opus Review | Astra・Sol Review | 外部 CLI タイムアウト |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `T1` | `low` | `low` / `low` | `low` / `low` | `low` | `low` | 5 分 |
| `T2` | `medium` | — / — | `medium` / `medium` | `medium` | `medium` | 10 分 |
| `T3` | `high` | `medium` / `medium` | `medium` / `medium` | `high` | `high` | 15 分 |
| `T4` | `xhigh` | — / `high` | `medium` / `high` | `xhigh` | `xhigh` | 20 分 |
| `T5` | `max` | `high` / `xhigh` | `high` / `xhigh` | `max` | `max` | 30 分 |
| `T6` | `ultra` | — / — | `high` / `xhigh` | `max` | `ultra` | 30 分 |

委任サブエージェントおよびフォローアップレビュー（`followup-reviewer`）の方針は [targets/agent-policies.toml](targets/agent-policies.toml) を正とする。

</details>

## 導入と更新

### 導入する

メイン checkout（`git worktree` ではない作業ツリー）のルートで、利用する 1 製品を指定して実行する。

| 導入先 | コマンド |
| --- | --- |
| Claude Code | `scripts/link-skills.sh --claude` |
| Codex | `scripts/link-skills.sh --codex`（既存 `~/.codex/AGENTS.md` がある場合は `--rules` を併用） |
| Antigravity | `scripts/link-skills.sh --antigravity` |

- 排他 1 環境リンク方式のため、別の製品を指定すると他製品の自管理リンク・Codex マーカー区間・不要な自管理 CLI は自動解除される。
- Antigravity・Codex では専用 CLI を `~/.local/bin/agent-skills` へ配置する。\
  `PATH` に `~/.local/bin` がない場合は、非対話シェルからも使えるよう `~/.zshenv` 等へ `export PATH="$HOME/.local/bin:$PATH"` を追加する。
- 導入完了時にログイン済みの外部 CLI を自動検出して並列レビュー構成を保存する。\
  導入直後は下の `check-skills` で導入状態と前提を確認する。

### 確認・更新する

| やりたいこと | Claude Code | Codex | Antigravity |
| --- | --- | --- | --- |
| 導入状態と前提を確認する | `/check-skills` | `$check-skills` | `/check-skills` |
| 導入済みのスキルを更新する | `/update-skills` | `$update-skills` | `/update-skills` |

ターミナルから最新版取り込み・再リンク・導入確認をまとめて行う場合は、既定ブランチのメイン checkout で次を実行する。

```bash
bash scripts/update-skills.sh --claude   # または --codex / --antigravity
```

- 進行中の作業（委任・レビュー・一括整備）を終えてから更新する。\
  更新・再リンク時にレビュー担当はログイン済み CLI に合わせて再設定される。
- 再リンク後に反映されない場合は、新しいセッションを開始するかアプリを再起動する（Antigravity CLI のスキル一覧は `/skills reload` でも更新可）。

### 詳細・環境別の設定

<details>
<summary>使う機能ごとの前提を確認する</summary>

#### 自動のレビュー・委任で使う前提

| 前提 | 使う場面 |
| --- | --- |
| Astra・Sol・Luna を指定できるサブエージェント | Codex の通常レビュー（設計・実装 Sol、Root 上位モデル時の設計 Astra）と探索・実装・確認の委任 |
| Google AI Ultra の個人アカウントでログイン済みの [`agy`](https://antigravity.google/docs/getting-started)（v1.5.24 で現行動作確認） | Antigravity の Neon・Carbon レビュー |
| Opus・Fable を利用できる Claude Code | Claude Code の通常レビュー（設計・実装 Opus、Root 上位モデル時の設計 Fable） |
| `perl`・Python 3 | Claude Code の Haiku への実装委任（`perl` は macOS 標準同梱） |
| Git・Python 3.9 以降（macOS は Homebrew 版 `git` 推奨） | 3 製品のレビュー、実装・確認の委任、一括整備 |

#### スキル固有の前提

| 前提 | 使う場面 |
| --- | --- |
| 追加担当の CLI・認証（Claude Code CLI / Codex CLI / `agy`） | 複数モデル並列レビューの接続確認と実行 |
| Python 3.11 以降 | 原稿からの配布物生成・照合、description チェック、テスト実行 |
| Python 3.9 以降 | `rename-files`、`--rules` 同期、専用 CLI（`agent-skills`）の配置・実行・診断 |
| `gh` のログイン | `list-github-todos`、`suggest-next-step` の PR 確認、CI ログ確認 |
| 操作可能なブラウザ（Antigravity CLI は Chrome） | `verify-web-ui` |
| macOS・Linux（WSL を含む）、並行委任用の Git 作業ツリー | `delegate-implementation` の worktree 補助 |
| `git sparse-checkout check-rules` | sparse checkout 環境での単独更新 |

</details>

<details>
<summary>リンク先・環境変数・導入オプション</summary>

既定のリンク先は次のとおり。

| 環境 | スキル | サブエージェント | 共通ルール | 専用 CLI |
| --- | --- | --- | --- | --- |
| Claude Code | `~/.claude/skills/` | `~/.claude/agents/` | `~/.claude/rules/agent-skills.md` | 不使用（`allowed-tools` を維持） |
| Codex | `~/.agents/skills/` | `~/.codex/agents/` | `~/.codex/AGENTS.md`（既存ファイルは `--rules` でマーカー区間を更新） | `~/.local/bin/agent-skills` → `<リポジトリ>/scripts/agent-skills` |
| Antigravity | `~/.gemini/config/skills/` | `~/.gemini/config/agents/` | `~/.gemini/config/rules/agent-skills.md` | `~/.local/bin/agent-skills` → `<リポジトリ>/scripts/agent-skills` |

- **環境変数**：`CLAUDE_CONFIG_DIR`（Claude Code 配置先）、`CODEX_HOME`（Codex のエージェント・ルール配置先）、`AGENT_SKILLS_BIN_DIR`（専用 CLI 入口）、`XDG_CONFIG_HOME`（専用 CLI・レビュー設定の配置先）、`XDG_CACHE_HOME`（`agy` モデル一覧キャッシュ配置先）、`XDG_DATA_HOME`（旧ランタイム配置先）、`XDG_STATE_HOME`（`--backup-replace` の退避先）。
- **導入オプション**：非既定ブランチ・未コミット変更・worktree からの実行は警告付きで続行する。\
  既存の管理外ファイルやリンクを退避して置き換える場合は `--backup-replace` を付ける。
- **保護動作**：既存の同名ファイルや管理外のリンクは上書きせず `skip` する（ただし `~/.local/bin/agent-skills` に管理外のファイルや別リンクがある場合は `--backup-replace` なしでは導入全体を停止する）。\
  自動検出時に判定不能だったレビュー担当は既存の有効設定があれば維持する。\
  ホームディレクトリ（`~`）を Antigravity のワークスペースに含めると `~/.agents/skills/` 配下が優先読み込みされるため注意する。

</details>

<details>
<summary>専用 CLI の常時許可（Antigravity・Codex）とロールバック手順</summary>

Antigravity・Codex ではホスト実行スクリプトを専用 CLI `agent-skills <サブコマンド>` で呼ぶ。\
サブコマンド単位のプレフィックス許可（Antigravity は `command(agent-skills <サブコマンド>)`、Codex は `prefix_rule(pattern=["agent-skills", "<サブコマンド>"], decision="allow")`）を設定すると承認待ちを減らせる。

| サブコマンド | 主な副作用・外部起動 | 常時許可の目安 |
| --- | --- | --- |
| `agent-skills review` | `artifacts/review-*/` 記録、`run` / `exec` 時に外部 CLI（`agy`・`codex`・`claude`）を起動（`exec --prepare-only` で事前確認可） | 推奨 |
| `agent-skills configure-reviews` | レビュー設定 JSON の読取・保存・復帰、外部 CLI のログイン・疎通確認 | 推奨 |
| `agent-skills worktree` | `artifacts/delegate-implementation/` 配下の worktree 操作（Codex 専用） | 推奨 |
| `agent-skills check-skills` | 読み取り専用の導入・リンク・CLI 診断 | 推奨 |
| `agent-skills list-github-todos` | `gh api graphql` の読み取り | 任意 |
| `agent-skills git-pr-state` | `git`・`gh pr view` の読み取り | 任意 |
| `agent-skills update-skills` | メイン checkout の `git fetch` / `merge --ff-only` と再同期 | **常時許可しない（個別承認）** |
| `agent-skills rename-run` | `artifacts/rename-files/` 配下に実行フォルダを作成 | 個別承認推奨 |

旧バージョンへ戻す場合は、checkout を戻したあとに自管理の専用 CLI リンクと設定を確認して解除し、戻した版の `scripts/link-skills.sh --<製品>`（Codex で既存 `AGENTS.md` のマーカー同期を使っていた場合は `--rules` を併用）で再導入して `agent-skills version` と `check-skills` で起動・同期状態を確認する。\
管理外の同名実ファイルや別 checkout のリンクを誤って消さないよう、リンク先が対象 checkout の `scripts/agent-skills` または旧ランタイム `runtime/current/bin/agent-skills` であることを確認して解除した場合のみ `cli.json` を削除する。\
`--backup-replace` で既存ファイルを退避していた場合は `${XDG_STATE_HOME:-$HOME/.local/state}/agent-skills/backup/` から必要に応じて復元し、レビュー担当の構成変更を含む場合は旧版の `configure-reviews` で再設定する。

```bash
# 1. リンク先が対象 checkout（または旧ランタイム）を指すときだけ解除し、cli.json と旧 current を削除する
checkout_root=$(pwd -P)
bin_dir="${AGENT_SKILLS_BIN_DIR:-$HOME/.local/bin}"
case "${XDG_CONFIG_HOME:-}" in /*) cfg_dir="$XDG_CONFIG_HOME" ;; *) cfg_dir="$HOME/.config" ;; esac
data_dir="${XDG_DATA_HOME:-$HOME/.local/share}"
cli="${bin_dir%/}/agent-skills"
rt="${data_dir%/}/agent-skills/runtime"
if [ -L "$cli" ]; then
  target=$(readlink "$cli")
  if [ "$target" = "$checkout_root/scripts/agent-skills" ] || [ "$target" = "$rt/current/bin/agent-skills" ]; then
    rm "$cli"
    rm -f "${cfg_dir%/}/agent-skills/cli.json"
    [ "$target" = "$rt/current/bin/agent-skills" ] && [ -d "$rt" ] && [ ! -L "$rt" ] && [ -L "$rt/current" ] && rm "$rt/current"
  else
    echo "skip: 対象外のリンクを保持します（以降の手順は確認後に実行してください）: $cli -> $target"
  fi
fi

# 2. 戻した版のリンカーで対象製品を再導入し、check-skills で状態を確認する
scripts/link-skills.sh --antigravity   # Codex（マーカー同期あり）は --codex --rules / Claude は --claude
```

</details>

<details>
<summary>一部だけチェックアウトしている場合（sparse checkout）</summary>

導入前に利用する 1 製品の配布物を展開する。

| 導入先 | コマンド |
| --- | --- |
| Claude Code | `git sparse-checkout add scripts dist/claude-code` |
| Codex | `git sparse-checkout add scripts dist/codex` |
| Antigravity | `git sparse-checkout add scripts dist/antigravity` |

non-cone 形式ではルートの管理ファイルも指定する（Codex の例）。

```bash
git sparse-checkout add '/.agent-skills-root' '/.gitignore' '/scripts/' '/dist/targets.tsv' '/dist/cli-targets.txt' '/dist/codex/'
```

</details>

## パッシブスキル

作業の内容や段階に応じて、エージェントが自動で使うスキルを選ぶ。

### 開発系

| スキル | エージェント | できること | 使う場面 |
| --- | --- | --- | --- |
| delegate-exploration | [Claude Code](dist/claude-code/skills/delegate-exploration/SKILL.md)・[Codex](dist/codex/skills/delegate-exploration/SKILL.md)・[Antigravity](dist/antigravity/skills/delegate-exploration/SKILL.md) | 定義・呼び出し元・既存パターンの広い探索を任せる | 検索範囲や調査対象が広いとき |
| review-plan | [Claude Code](dist/claude-code/skills/review-plan/SKILL.md)・[Codex](dist/codex/skills/review-plan/SKILL.md)・[Antigravity](dist/antigravity/skills/review-plan/SKILL.md) | 設定した担当が設計案を独立して読み、要件・前提・確認方法に抜けや誤りがないか確認する | 選択肢や前提判断を含む計画の提示前・実装前 |
| delegate-implementation | [Claude Code](dist/claude-code/skills/delegate-implementation/SKILL.md)・[Codex](dist/codex/skills/delegate-implementation/SKILL.md)・[Antigravity](dist/antigravity/skills/delegate-implementation/SKILL.md) | コードや文書の編集をサブエージェントに任せる | 変更範囲と確認方法が決まった編集 |
| delegate-verification | [Claude Code](dist/claude-code/skills/delegate-verification/SKILL.md)・[Codex](dist/codex/skills/delegate-verification/SKILL.md)・[Antigravity](dist/antigravity/skills/delegate-verification/SKILL.md) | テスト・lint・ビルド・CI 出力の確認を任せる | テストの実行や長い失敗ログの切り分け |
| verify-web-ui | [Claude Code](dist/claude-code/skills/verify-web-ui/SKILL.md)・[Codex](dist/codex/skills/verify-web-ui/SKILL.md)・[Antigravity](dist/antigravity/skills/verify-web-ui/SKILL.md) | ブラウザで画面の表示や操作を確かめる | Web アプリの表示・遷移・入力が変わるとき |
| review-changes | [Claude Code](dist/claude-code/skills/review-changes/SKILL.md)・[Codex](dist/codex/skills/review-changes/SKILL.md)・[Antigravity](dist/antigravity/skills/review-changes/SKILL.md) | 設定した担当が差分を独立して読み、不具合・回帰や既存設計との整合を確認する | 動作・説明の意味や構造が変わる変更の完了報告・コミット・PR の前 |
| report-in-japanese | [Claude Code](dist/claude-code/skills/report-in-japanese/SKILL.md)・[Codex](dist/codex/skills/report-in-japanese/SKILL.md)・[Antigravity](dist/antigravity/skills/report-in-japanese/SKILL.md) | 前提・変更前後・確認結果を自然な日本語で伝える | 報告・進捗・質問・完了説明を書くとき |

## アクティブスキル

使いたいスキルを選び、Claude Code・Antigravity では `/スキル名`、Codex では `$スキル名` で呼び出す。

### リファクタリング系

| 工程 | スキル | エージェント | できること |
| --- | --- | --- | --- |
| 1〜6 | refactor-codebase | [Claude Code](dist/claude-code/skills/refactor-codebase/SKILL.md)・[Codex](dist/codex/skills/refactor-codebase/SKILL.md)・[Antigravity](dist/antigravity/skills/refactor-codebase/SKILL.md) | 6 工程を順に実施し、検証・レビュー・コミットを記録する |
| 1 | align-architecture | [Claude Code](dist/claude-code/skills/align-architecture/SKILL.md)・[Codex](dist/codex/skills/align-architecture/SKILL.md)・[Antigravity](dist/antigravity/skills/align-architecture/SKILL.md) | 既存の設計方針から外れた責務や依存を直す |
| 2 | simplify-code | [Claude Code](dist/claude-code/skills/simplify-code/SKILL.md)・[Codex](dist/codex/skills/simplify-code/SKILL.md)・[Antigravity](dist/antigravity/skills/simplify-code/SKILL.md) | 過剰な抽象化や未使用コードを取り除く |
| 3 | restructure-code | [Claude Code](dist/claude-code/skills/restructure-code/SKILL.md)・[Codex](dist/codex/skills/restructure-code/SKILL.md)・[Antigravity](dist/antigravity/skills/restructure-code/SKILL.md) | 責務の混在や重複を整理する |
| 4 | refine-tests | [Claude Code](dist/claude-code/skills/refine-tests/SKILL.md)・[Codex](dist/codex/skills/refine-tests/SKILL.md)・[Antigravity](dist/antigravity/skills/refine-tests/SKILL.md) | 検出力を落とさずにテストを整理する |
| 5 | reorder-declarations | [Claude Code](dist/claude-code/skills/reorder-declarations/SKILL.md)・[Codex](dist/codex/skills/reorder-declarations/SKILL.md)・[Antigravity](dist/antigravity/skills/reorder-declarations/SKILL.md) | 挙動を変えずに宣言を並べ替える |
| 6 | sync-docs | [Claude Code](dist/claude-code/skills/sync-docs/SKILL.md)・[Codex](dist/codex/skills/sync-docs/SKILL.md)・[Antigravity](dist/antigravity/skills/sync-docs/SKILL.md) | 文書の内容を現在の実装に合わせる |

### 導入系

| スキル | エージェント | できること |
| --- | --- | --- |
| check-skills | [Claude Code](dist/claude-code/skills/check-skills/SKILL.md)・[Codex](dist/codex/skills/check-skills/SKILL.md)・[Antigravity](dist/antigravity/skills/check-skills/SKILL.md) | コマンド・認証・リンクなど、スキルを使う前提を確認する |
| update-skills | [Claude Code](dist/claude-code/skills/update-skills/SKILL.md)・[Codex](dist/codex/skills/update-skills/SKILL.md)・[Antigravity](dist/antigravity/skills/update-skills/SKILL.md) | スキル集を更新し、呼び出した環境のリンクを整えて他製品の自管理リンクを解除し導入状態を確認する |

### 設定系

| スキル | エージェント | できること |
| --- | --- | --- |
| configure-reviews | [Claude Code](dist/claude-code/skills/configure-reviews/SKILL.md)・[Codex](dist/codex/skills/configure-reviews/SKILL.md)・[Antigravity](dist/antigravity/skills/configure-reviews/SKILL.md) | ログイン済み CLI からの自動設定や応答確認をもとに、今後の設計・実装レビューの担当を保存する |

### 補助系

| スキル | エージェント | できること |
| --- | --- | --- |
| suggest-next-step | [Claude Code](dist/claude-code/skills/suggest-next-step/SKILL.md)・[Codex](dist/codex/skills/suggest-next-step/SKILL.md)・[Antigravity](dist/antigravity/skills/suggest-next-step/SKILL.md) | 進捗から次の作業を一つ提案する |
| list-github-todos | [Claude Code](dist/claude-code/skills/list-github-todos/SKILL.md)・[Codex](dist/codex/skills/list-github-todos/SKILL.md)・[Antigravity](dist/antigravity/skills/list-github-todos/SKILL.md) | 自分が対応する GitHub の Issue・PR・メンションを一覧にする |

### 雑務系

| スキル | エージェント | できること |
| --- | --- | --- |
| rename-files | [Claude Code](dist/claude-code/skills/rename-files/SKILL.md)・[Codex](dist/codex/skills/rename-files/SKILL.md)・[Antigravity](dist/antigravity/skills/rename-files/SKILL.md) | 内容に合わせてファイルを `YYYY-MM-DD_名前.拡張子` に改名する |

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
    Dist -- "リンク" --> Agents["Claude Code・Codex・Antigravity"]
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
| サブエージェントのモデル・推論レベル方針 | `targets/agent-policies.toml` |

定義の項目と資材の配置ルールは [作成・変更ルール](AGENTS.md) を参照する。

<details>
<summary>配布物と実行記録の扱い</summary>

[dist/](dist/) の配布物は Git で追跡する。\
実行記録はメイン checkout の `artifacts/<スキル名>/<製品>/`（製品に依らないスキルは `artifacts/<スキル名>/`）に保存する。

</details>

### 配布物を生成・確認する

全体を展開した checkout で Python 3.11 以降を使って実行し、確認が通ったら原稿と配布物を一緒にコミットする。

```bash
python3 scripts/build-skills.py --write
python3 scripts/build-skills.py --check
scripts/check-descriptions.sh
python3 -B scripts/run-tests.py
git diff --check
```

<details>
<summary>配布先を追加する</summary>

[Claude Code](targets/claude-code/target.toml) や [Codex](targets/codex/target.toml) と同じ形式で `targets/<製品>/target.toml` と `targets/<製品>/skills/<名前>/execution.md` を追加する。\
サブエージェントを使う場合は `targets/<製品>/agents/` に定義本体を置き、`targets/agent-policies.toml` に方針（`fixed` / `inherit` / `root_mapped`）を登録する。\
ただし現行の `scripts/build-skills.py` は `claude-code`・`codex`・`antigravity` の 3 形式（`root_mapped` は `claude-code`・`codex` のみ）に対応しているため、新しい製品形式を追加する場合は `scripts/safe_env.py`・`scripts/review_config.py`・`scripts/review_providers.py`・`scripts/check_skills.py`・`scripts/link-skills.sh`・`scripts/build-skills.py` の定義と描画・検証処理も合わせて拡張する。

</details>

## 関連情報

| 知りたいこと | 参照先 |
| --- | --- |
| 配置・呼び出し設定・変更時の確認 | [スキルの追加・変更ルール](AGENTS.md) |
| 各環境のレビュー・リファクタリング・PR の判断基準 | [共通の判断基準](references/) |
| Codex で監査結果を GitHub Issue にまとめ、判断が残った項目を Claude Code で再確認する手順 | [セキュリティ監査スキル](https://github.com/nir-nmttg/security-audit-workflow) |
| ディレクトリの責務・設計意図・注意点を README に残す方法 | [README を設計判断の記録に使う例](https://gist.github.com/nir-nmttg/84d8e13fa9904cbfe56d05b1a7e90970) |
| 利用・改変・配布の条件 | [MIT License](LICENSE) |
