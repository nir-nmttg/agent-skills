# agent-skills

Claude Code・Codex・Antigravity に、役割分担と品質ゲートを組み込む汎用スキル集。

| 特徴 | 内容 |
| --- | --- |
| **3 製品で共通の開発体験** | Claude Code・Codex・Antigravity に同じスキル体系とパッシブスキル発動ルールを配置し、どの環境でも同じ流れで開発できる |
| **分業と品質ゲート** | 設計・判断は Root が担い、広い探索・編集・検証はサブエージェントへ委任する。計画作成後・テスト後・完了報告やコミット前の節目で該当するレビューや画面確認を挟む |
| **複数モデルによる並列レビュー** | 導入時（`link-skills.sh`）にログイン済みの Claude・GPT・Gemini CLI を自動検出して並列レビューを設定する（手動調整・実応答確認・単体復帰は `configure-reviews` で行える） |

## 導入後の開発フロー

```mermaid
flowchart TD
    accTitle: agent-skills 導入後の開発フロー（複数モデル並列レビュー構成）
    accDescr {
        会話全体を通して、mark-session-status による状態表示と report-in-japanese による進捗・質問・報告が随時働く。
        調査・設計では、広い探索を委任して Root が計画を作成し、review-plan で Fable・Astra・Carbon が同じ入力を並列レビューして Root が突合・判断する。
        実装・検証では、条件に合う編集とテストを各製品のサブエージェントへ委任する。
        品質ゲートでは、構造変更があれば review-architecture、Web UI 変更があれば verify-web-ui を通し、完了報告・コミット前に review-changes で Opus・Astra・Carbon が並列レビューして Root が突合・判断する。
        すべて通過したら依頼に応じてコミット・PR を作成し、report-in-japanese で完了報告する。
    }

    subgraph Cross["会話全体を通して随時サポート"]
        direction LR
        Emoji["状態表示: mark-session-status"]
        Report["進捗・質問・報告: report-in-japanese"]
    end

    Start(["依頼を受け取る"])

    subgraph Phase1["① 調査・設計"]
        Explore["広い探索を委任: delegate-exploration（該当時）"]
        Plan["Root が設計・計画を作成"]
        subgraph PlanReview["設計レビュー: review-plan（計画提示・実装前 / 並列実行）"]
            PR1["Fable（Claude）"]
            PR2["Astra（GPT）"]
            PR3["Carbon（Gemini）"]
        end
        PlanJudge{"Root が指摘を突合・判断"}
        Explore --> Plan
        Plan --> PR1
        Plan --> PR2
        Plan --> PR3
        PR1 --> PlanJudge
        PR2 --> PlanJudge
        PR3 --> PlanJudge
        PlanJudge -- "見直し" --> Plan
    end

    subgraph Phase2["② 実装・検証"]
        Impl["編集を委任: delegate-implementation（該当時）"]
        Verify["テスト・lint を委任: delegate-verification（該当時）"]
        Impl --> Verify
    end

    subgraph Phase3["③ 品質ゲート（該当するものをすべて実行）"]
        GateStruct{"設計適合: review-architecture（構造変更 / 複数モデル対応）"}
        GateUI{"画面確認: verify-web-ui（Web UI 変更）"}
        subgraph DiffReview["差分レビュー: review-changes（意味が変わる差分 / 並列実行）"]
            DR1["Opus（Claude）"]
            DR2["Astra（GPT）"]
            DR3["Carbon（Gemini）"]
        end
        DiffJudge{"Root が指摘を突合・判断"}
        GateStruct -- "OK / 該当なし" --> GateUI
        GateUI -- "OK / 該当なし" --> DR1
        GateUI -- "OK / 該当なし" --> DR2
        GateUI -- "OK / 該当なし" --> DR3
        DR1 --> DiffJudge
        DR2 --> DiffJudge
        DR3 --> DiffJudge
    end

    Commit["コミット / PR（依頼時）"]
    Done(["完了報告: report-in-japanese"])

    Start --> Explore
    Plan -- "該当なし" --> Impl
    PlanJudge -- "OK" --> Impl
    Verify --> GateStruct
    GateStruct -- "修正" --> Impl
    GateUI -- "修正" --> Impl
    GateUI -- "差分レビュー不要" --> Commit
    DiffJudge -- "修正" --> Impl
    DiffJudge -- "OK" --> Commit
    Commit --> Done
```

図の 3 モデル並列レビューはログイン済み CLI が揃った環境の構成例（未設定時や外部 CLI 未ログイン時は各製品の既定モデル 1 体で完結し、修正箇所だけの再確認は Root と同じモデルの読み取り専用サブエージェント 1 体で行う）。\
パッシブスキルは、ユーザーの明示的な省略指示や非対話ワーカー実行時には自動発動しない。\
各スキルの詳しい発動条件は [パッシブスキル](#パッシブスキル) の表を参照する。

| 役割 | Claude Code | Codex | Antigravity |
| --- | --- | --- | --- |
| 設計・判断・進行（Root） | セッションで選んだモデル | セッションで選んだモデル | セッションで選んだモデル |
| 探索・編集・確認の委任 | Haiku（推論レベル `max`） | Luna（推論レベル `max`） | カスタムサブエージェント（探索・確認 `flash` / 実装 `pro`） |
| 設計レビュー（既定） | Fable | Astra | Carbon |
| 実装・設計適合レビュー（既定） | Opus | Astra | Carbon |

上表の委任サブエージェントおよび再レビュー（`followup-reviewer`）のモデル・推論レベル設定は `targets/agent-policies.toml` を正とする（通常レビュー担当のモデル・推論レベル対応表は `scripts/review_providers.py` を正とする）。

| レビュー方針 | 特徴 | 設定と適用範囲 |
| --- | --- | --- |
| **複数モデル並列レビュー（自動設定・推奨）** | 導入・更新時（`link-skills.sh`）にログイン済みの外部 CLI（Claude Code CLI・Codex CLI・`agy`）を自動検出し、同じ入力を独立レビューする並列構成を保存する。 | `${XDG_CONFIG_HOME:-~/.config}/agent-skills/reviews/<製品>.json` に保存し、別リポジトリや新しいチャットでも自動・明示のレビュー、一括整備、前提確認に適用される。再検出（`auto`）・実応答確認付きの手動変更（`save`）・単体復帰（`reset`）は Claude Code・Antigravity では `/configure-reviews`、Codex では `$configure-reviews` で行う。 |
| **自製品完結レビュー（外部 CLI 未ログイン時・単体指定時）** | 自製品内だけで完結し、設計・実装・設計適合レビューを各製品の既定モデル（Claude Code は設計 Fable・差分 Opus）1 体が担当する。 | 外部 CLI 未ログイン時は自動でこの構成になる。単体に戻す場合は `configure-reviews` の `reset` を使う（次回の `link-skills.sh` / `update-skills.sh` 実行時にはログイン済み CLI に合わせて再設定される）。 |

いずれの方針でも、レビューの推論レベルは Root の系統（`gemini` / `claude` / `codex`）と推論レベルを共通の内部ティア（`T1`〜`T6`）へ変換したうえで、内部対応表（`scripts/review_providers.py`）を通じて各担当に合わせて決まる。\
Codex・Claude が Root の場合は Carbon を `low`→`low`・`medium`/`high`→`medium`・`xhigh`/`max`/`ultra`→`high`（Fable・Opus は `ultra`→`max`）、Gemini が Root の場合は Carbon を `low`/`medium`/`high` 同値（`xhigh` 以上は `high`）・Fable・Opus と Astra を `low`→`low`・`medium`→`high`・`high`→`xhigh` へ変換し、上限超過時は上限へ丸める。\
外部 CLI レビューの実行タイムアウトも、適用後の推論レベルに応じて切り替わる。

## 導入と更新

### 導入する

メイン checkout（`git worktree` ではない元の作業ツリー）のルートで、利用する 1 つの製品を指定して実行する。

| 導入先 | コマンド |
| --- | --- |
| Claude Code | `scripts/link-skills.sh --claude` |
| Codex | `scripts/link-skills.sh --codex` |
| Antigravity | `scripts/link-skills.sh --antigravity` |

- 排他 1 環境リンク方式のため、別の製品を指定すると他製品の自管理リンク・Codex のマーカー区間・不要になった自管理 CLI が自動で解除される。
- Antigravity または Codex を導入する場合は、ホスト実行スクリプト用の専用 CLI を `~/.local/bin/agent-skills`（スナップショット本体は `~/.local/share/agent-skills/runtime/`）へ配置する。\
  `PATH` に `~/.local/bin` が含まれていない環境では、非対話シェルからも使えるよう zsh は `~/.zshenv`（bash は `~/.bashrc` 等）へ `export PATH="$HOME/.local/bin:$PATH"` を追加する（デスクトップアプリは必要に応じて再起動する）。
- CLI 配置を伴う導入は、未レビュー変更の誤実行を防ぐため既定ブランチのクリーンな状態でのみ許可する。\
  開発確認で作業ブランチや未コミット変更を反映したい場合だけ `--allow-dirty` を明示指定する。\
  メイン checkout を別パスへ移動・削除した後に引き継ぐ場合は `scripts/link-skills.sh --<製品> --takeover-runtime` を実行する（旧ランタイムの手動削除だけでは壊れたスキルリンクは貼り替わらない）。
- 既存の通常ファイル `~/.codex/AGENTS.md` がある Codex 環境では、`--rules` を併用してパッシブスキル発動ルール（専用マーカー区間）を同期する（例: `scripts/link-skills.sh --codex --rules`）。
- 既存の同名ファイルや管理外のリンクは上書きしない（Codex の通常ファイル `AGENTS.md` のみ、`--rules` 指定時に専用マーカー区間を追記・更新する）。\
  別場所へのリンクがある場合は `skip` されるため、リンク先に発動ルールがあるか確認する。\
  ただし `~/.local/bin/agent-skills` に管理外のファイルや別リンクがある場合は誤承認を防ぐため導入全体を停止する。
- 導入・更新の完了時に、ログイン済みの外部 CLI（`claude auth status`・`codex login status`・`agy models`）を自動検出して `${XDG_CONFIG_HOME:-~/.config}/agent-skills/reviews/<製品>.json` を上書き保存する（外部 CLI が未ログインなら自製品の既定モデル 1 体で保存する）。\
  実行時に判定不能（一時タイムアウト等）だった担当は既存の有効設定があれば維持して注記する。
- 導入直後は次の「確認・更新する」にある `check-skills` で導入状態と前提を確認する。

### 確認・更新する

| やりたいこと | Claude Code | Codex | Antigravity |
| --- | --- | --- | --- |
| 導入直後に導入状態と前提を確認する | `/check-skills` | `$check-skills` | `/check-skills` |
| 導入済みのスキルを更新する | `/update-skills` | `$update-skills` | `/update-skills` |

メイン checkout が既定ブランチにいる状態で、最新版の取り込み・指定製品のリンク整備・導入状態の確認をまとめて行う場合は次を実行する（確認結果は出力で確認する）。

```bash
bash scripts/update-skills.sh --claude   # または --codex / --antigravity
```

- 旧版からの更新時に引数なしまたは `--all` の `update-skills.sh` を実行すると、取り込み後のリンカー呼び出しが終了コード 2 で失敗するため、利用する製品を指定（`--claude` / `--codex` / `--antigravity`）して再実行する。
- 進行中の作業（委任・レビュー・リファクタリングの再レビューや工程確定を含む）を終えてから更新する。\
  更新・再リンク時にレビュー担当はログイン済み CLI に合わせて自動で再設定される（自動設定を飛ばした場合や手動調整したい場合は `configure-reviews` で `auto`・`save`・`reset` を使う）。
- スキルの追加・改名・削除後や手動更新後にリンクだけを整えたい場合は、利用する 1 製品を指定して `scripts/link-skills.sh` を再実行する（Codex で既存 `AGENTS.md` のルールも揃える場合は `--rules` を併用する）。\
  たとえば Codex なら `scripts/link-skills.sh --codex --rules` を使う。
- 再リンクしても反映されない場合は、新しいセッションを始めるか Codex を再起動する（Antigravity CLI のスキル一覧は `/skills reload` でも更新できるが、カスタムサブエージェントの追加・更新の反映には新しいセッションを開始する）。

### 詳細・環境別の設定

<details>
<summary>使う機能ごとの前提を確認する</summary>

#### 自動のレビュー・委任で使う前提

| 前提 | 使う場面 |
| --- | --- |
| Astra・Luna を指定できるサブエージェント | Codex の通常レビューと探索・実装・確認の委任 |
| Google AI Ultra の個人アカウントでログイン済みの [`agy`](https://antigravity.google/docs/getting-started)（`--disable-slash-commands` は v1.1.9 以降、`/skills` 確認は v1.5.14 以降、現行動作は v1.5.24 で確認） | Antigravity の Carbon レビューの利用 |
| Fable・Opus を利用できる Claude Code | Claude Code の通常レビュー（設計 Fable・実装/設計適合 Opus） |
| `perl`・`jq` | Claude Code の Haiku への実装委任（`guard.sh`・`locked.sh`） |
| Git と Python 3.9 以降（macOS のサンドボックス環境では Apple xcrun シムを避けるため Homebrew 版 `git` を推奨） | 3 製品のレビュー、実装・確認の委任、一括整備 |
| メインセッションが auto モードであること | Claude Code で実装を Haiku に委任するとき |

#### スキル固有の前提

| 前提 | 使う場面 |
| --- | --- |
| 追加する担当の CLI・認証 | 複数モデルでのレビューの接続確認と実行（他製品から使う GPT は Codex CLI、Carbon は `agy`、他製品から使う Fable・Opus は Claude Code CLI） |
| Python 3.11 以降 | 原稿からの配布物生成・照合 |
| `gh` のログイン | list-github-todos、suggest-next-step の PR 確認、CI のログ確認 |
| 現在の会話名を読み書きできるデスクトップ環境 | mark-session-status |
| 操作可能なブラウザ（Antigravity CLI は Chrome） | verify-web-ui |
| Python 3.9 以降 | rename-files、`--rules` でのルール同期・切替時のマーカー区間除去、Codex・Antigravity の専用 CLI（`agent-skills`）の配置・実行・診断、Claude Code 切替時の自管理 CLI 解除 |
| macOS・Linux（WSL を含む） | Claude Code・Codex の delegate-implementation の worktree 補助と 3 製品の refactor-codebase |
| 未コミットの変更がない Git 作業ツリー | refactor-codebase |
| `git sparse-checkout check-rules` | 一部のディレクトリだけを展開したスキル集での単独更新 |

</details>

<details>
<summary>リンク先と環境変数を確認する</summary>

| 環境 | スキル | サブエージェント | 共通ルール | 専用 CLI |
| --- | --- | --- | --- | --- |
| Claude Code | `~/.claude/skills/` | `~/.claude/agents/` | `~/.claude/rules/agent-skills.md` | 不使用（`allowed-tools` を維持） |
| Codex | `~/.agents/skills/` | `~/.codex/agents/` | `~/.codex/AGENTS.md`（既存ファイルがある場合は `--rules` でマーカー区間を更新） | `~/.local/bin/agent-skills` → `~/.local/share/agent-skills/runtime/current/bin/agent-skills` |
| Antigravity | `~/.gemini/config/skills/` | `~/.gemini/config/agents/` | `~/.gemini/config/rules/agent-skills.md` | `~/.local/bin/agent-skills` → `~/.local/share/agent-skills/runtime/current/bin/agent-skills` |

- `CLAUDE_CONFIG_DIR` で Claude Code のスキル・サブエージェント・共通ルールのリンク先を指定できる。\
  `CODEX_HOME` で Codex のサブエージェント・共通ルール（`AGENTS.md`）の配置先を指定できる。\
  `AGENT_SKILLS_BIN_DIR` で専用 CLI 入口の配置先、`XDG_DATA_HOME` でランタイムスナップショット（`$XDG_DATA_HOME/agent-skills/runtime/`）の配置先を変更できる。\
  既存の通常ファイル `~/.codex/AGENTS.md` がある環境で `--rules` を付けて実行すると、既存の記述を壊さずに専用マーカー区間だけを追記・更新する（別場所へのリンクは `skip` される）。
- Git checkout では追跡済みの製品ファイル、アーカイブでは同梱の `files.txt` をもとに、配布物が揃っていることを確認してからリンクする。\
  同名の既存ファイルや管理外のリンクは上書きせず、そのまま残す。
- ホームディレクトリ（`~`）を Antigravity のワークスペースに含めると、`~/.agents/skills/` 配下の管理外スキルが優先読み込みされるため注意する。

</details>

<details>
<summary>専用 CLI の常時許可（Antigravity・Codex）とロールバック手順</summary>

Antigravity と Codex では、ホスト実行スクリプトを専用 CLI `agent-skills <サブコマンド>` として呼び出す。\
サブコマンド単位のプレフィックス許可（Antigravity は Settings → Permissions の `command(agent-skills <サブコマンド>)`、Codex は `prefix_rule(pattern=["agent-skills", "<サブコマンド>"], decision="allow")`）を使うと、安全な管理コマンドの承認待ちを減らせる。

| サブコマンド | 主な副作用・外部起動 | 常時許可の目安 |
| --- | --- | --- |
| `agent-skills workflow` | 対象リポジトリのブランチ作成、`artifacts/refactor-codebase/` 記録、Git 読取 | 推奨 |
| `agent-skills review` | `artifacts/review-*/` 記録、`run` 時に固定入力で設定済み外部 CLI（`agy`・`codex`・`claude`）を起動 | 推奨 |
| `agent-skills configure-reviews` | `${XDG_CONFIG_HOME:-~/.config}/agent-skills/reviews/<製品>.json` の読取・保存・単体復帰、`auto` 時のログイン確認、`probe` 時の固定確認文による外部 CLI 疎通確認（`probe` を個別承認にしたい場合は `show`・`auto`・`save`・`reset` ごとに許可する） | 推奨 |
| `agent-skills worktree` | `artifacts/delegate-implementation/` 配下の worktree 作成・差分確認・反映・片づけ（Codex 専用、`--discard` による残存変更の破棄を含む） | 推奨 |
| `agent-skills changes` | `artifacts/delegate-verification/` 配下の作業ツリー前後比較 | 推奨 |
| `agent-skills check-skills` | 読み取り専用の導入・リンク・CLI 世代診断のみ | 推奨 |
| `agent-skills list-github-todos` | `gh api graphql` の読み取りクエリのみ | 任意 |
| `agent-skills git-pr-state` | `git`・`gh pr view` の読み取りのみ | 任意 |
| `agent-skills update-skills` | メイン checkout の `git fetch`・`merge --ff-only` とリンク・ランタイム再同期（例外的にメイン checkout の `update-skills.sh` を実行する） | **常時許可しない（個別承認）** |
| `agent-skills rename-run` | `artifacts/rename-files/` 配下に実行フォルダを作成 | 個別承認推奨 |

旧バージョンへ戻す場合は、checkout を戻したあとに次を実行して専用 CLI とランタイムスナップショットを削除する（`AGENT_SKILLS_BIN_DIR` や `XDG_DATA_HOME` を変更している場合は実際の配置先に置き換え、登録した常時許可ルールも必要に応じて見直す）。\
レビュー担当の構成変更を含む更新から戻した場合、`${XDG_CONFIG_HOME:-~/.config}/agent-skills/reviews/<製品>.json` が旧版の候補と合わずエラーになることがあるため、戻したあとに旧版の `configure-reviews`（または `reset`）で設定し直す。

```bash
rm -f "${AGENT_SKILLS_BIN_DIR:-$HOME/.local/bin}/agent-skills"
rm -rf "${XDG_DATA_HOME:-$HOME/.local/share}/agent-skills/runtime"
```

</details>

<details>
<summary>一部だけチェックアウトしている場合（sparse checkout）</summary>

sparse checkout を使っている場合は、導入前に利用する 1 製品の配布物を丸ごと展開する。

| 導入先 | コマンド |
| --- | --- |
| Claude Code | `git sparse-checkout add scripts dist/claude-code` |
| Codex | `git sparse-checkout add scripts dist/codex` |
| Antigravity | `git sparse-checkout add scripts dist/antigravity` |

non-cone 形式では、ルートの管理ファイルもあわせて指定する。\
既存の non-cone 環境から更新する場合は、先に `/dist/cli-targets.txt` を展開対象へ追加してから再リンクする（Claude Code 単体導入は追加前でも継続できる）。\
次は Codex 用の例で、末尾には利用する製品の配布ディレクトリを指定する。

```bash
git sparse-checkout add '/.agent-skills-root' '/.gitignore' '/scripts/' '/dist/targets.tsv' '/dist/cli-targets.txt' '/dist/codex/'
```

</details>

## パッシブスキル

作業の内容や段階に応じて、エージェントが自動で使うスキルを選ぶ。

### 開発系

| スキル | エージェント | できること | 使う場面 |
| --- | --- | --- | --- |
| mark-session-status | [Claude Code](dist/claude-code/skills/mark-session-status/SKILL.md)・[Codex](dist/codex/skills/mark-session-status/SKILL.md)・[Antigravity](dist/antigravity/skills/mark-session-status/SKILL.md) | セッション名やチャット名に作業段階の絵文字を付ける | デスクトップでの初回・段階変更・ターン終了前 |
| delegate-exploration | [Claude Code](dist/claude-code/skills/delegate-exploration/SKILL.md)・[Codex](dist/codex/skills/delegate-exploration/SKILL.md)・[Antigravity](dist/antigravity/skills/delegate-exploration/SKILL.md) | 定義・呼び出し元・既存パターンの広い探索を任せる | 検索範囲や調査対象が広いとき |
| review-plan | [Claude Code](dist/claude-code/skills/review-plan/SKILL.md)・[Codex](dist/codex/skills/review-plan/SKILL.md)・[Antigravity](dist/antigravity/skills/review-plan/SKILL.md) | 設定した担当が設計案を独立して読み、要件・前提・確認方法に抜けや誤りがないか確認する | 選択肢や前提判断を含む計画の提示前・実装前 |
| delegate-implementation | [Claude Code](dist/claude-code/skills/delegate-implementation/SKILL.md)・[Codex](dist/codex/skills/delegate-implementation/SKILL.md)・[Antigravity](dist/antigravity/skills/delegate-implementation/SKILL.md) | コードや文書の編集をサブエージェントに任せる | 変更範囲と確認方法が決まった編集 |
| delegate-verification | [Claude Code](dist/claude-code/skills/delegate-verification/SKILL.md)・[Codex](dist/codex/skills/delegate-verification/SKILL.md)・[Antigravity](dist/antigravity/skills/delegate-verification/SKILL.md) | テスト・lint・ビルド・CI 出力の確認を任せる | テストの実行や長い失敗ログの切り分け |
| review-architecture | [Claude Code](dist/claude-code/skills/review-architecture/SKILL.md)・[Codex](dist/codex/skills/review-architecture/SKILL.md)・[Antigravity](dist/antigravity/skills/review-architecture/SKILL.md) | 差分の配置・責務・依存が既存設計に沿っているか確認する | 構造上の判断を含む変更のテスト後・実装レビュー前 |
| verify-web-ui | [Claude Code](dist/claude-code/skills/verify-web-ui/SKILL.md)・[Codex](dist/codex/skills/verify-web-ui/SKILL.md)・[Antigravity](dist/antigravity/skills/verify-web-ui/SKILL.md) | ブラウザで画面の表示や操作を確かめる | Web アプリの表示・遷移・入力が変わるとき |
| review-changes | [Claude Code](dist/claude-code/skills/review-changes/SKILL.md)・[Codex](dist/codex/skills/review-changes/SKILL.md)・[Antigravity](dist/antigravity/skills/review-changes/SKILL.md) | 設定した担当が差分を独立して読み、不具合や回帰がないか確認する | 動作や説明の意味が変わる変更の完了報告・コミット・PR の前 |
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
| configure-reviews | [Claude Code](dist/claude-code/skills/configure-reviews/SKILL.md)・[Codex](dist/codex/skills/configure-reviews/SKILL.md)・[Antigravity](dist/antigravity/skills/configure-reviews/SKILL.md) | ログイン済み CLI からの自動設定や応答確認をもとに、今後の設計・差分レビューの担当を保存する |

既定の担当や設定ファイルの保存先・適用範囲は [導入後の開発フロー](#導入後の開発フロー) を参照する。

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

全製品のサブエージェントのモデル・推論レベル方針は `targets/agent-policies.toml` で一元管理し（`root_mapped` は `scripts/review_providers.py` の対応表を参照）、`scripts/build-skills.py` で `dist/` へ注入する。\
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

[Claude Code](targets/claude-code/target.toml) や [Codex](targets/codex/target.toml) と同じ形式で、製品の識別子、コマンドの別名、表示名（`display_name`）、配布形式、スキル・サブエージェント・共通ルール（`[rules]`）の導入先、必要に応じて `host_execution_note` と `cli_host_commands` を登録する。\
`include_skills` で必要なスキルとその依存だけを選び、共通の本文で表せない実行手順をその製品の `execution.md` に追加する。\
サブエージェントを使う場合（`claude-code`・`codex`・`antigravity` 形式）は、`targets/<製品>/agents/` に定義本体を置き、`targets/agent-policies.toml` に `fixed`（委任固定）・`inherit`（再レビュー継承）・`root_mapped`（`scripts/review_providers.py` の対応表連動）のいずれかで登録する。

</details>

## 関連情報

| 知りたいこと | 参照先 |
| --- | --- |
| 配置・呼び出し設定・変更時の確認 | [スキルの追加・変更ルール](AGENTS.md) |
| 各環境のレビュー・リファクタリング・PR の判断基準 | [共通の判断基準](references/) |
| Codex で監査結果を GitHub Issue にまとめ、判断が残った項目を Claude Code で再確認する手順 | [セキュリティ監査スキル](https://github.com/nir-nmttg/security-audit-workflow) |
| ディレクトリの責務・設計意図・注意点を README に残す方法 | [README を設計判断の記録に使う例](https://gist.github.com/nir-nmttg/84d8e13fa9904cbfe56d05b1a7e90970) |
| 利用・改変・配布の条件 | [MIT License](LICENSE) |
