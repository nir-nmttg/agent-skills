# agent-skills

Claude Code・Codex・Antigravity・OpenCode に、役割分担と品質ゲートを組み込む汎用スキル集。

| 特徴 | 内容 |
| --- | --- |
| **4 製品共通のスキル** | Claude Code・Codex・Antigravity・OpenCode で同じ名前のスキルを使える |
| **分業と品質確認** | 広い調査や実装、検証を委任でき、合議による設計や画面確認も個別に使える |
| **複数モデルの並列レビュー** | 製品の既定担当や設定した外部 CLI 担当が同じ入力を独立してレビューする |

## スキルの選び方

Root は依頼や作業状況に応じて、[パッシブスキル](#パッシブスキル)を個別に選ぶ。\
確実に使いたいときは Claude Code・Antigravity・OpenCode で `/スキル名`、Codex で `$スキル名` を指定する。

```mermaid
flowchart TD
    accTitle: Root が作業に合わせて選べるパッシブスキル
    accDescr {
        Root は自分で作業するか、探索、実装、検証の委任、MAGI の利用提案、画面確認、差分レビューから必要なものを選ぶ。
        図の各分岐は組み合わせて利用できる。
    }
    Root["Root（セッション選択モデル）"] --> Direct["直接作業"]
    Root --> Explore["探索を委任<br/>delegate-codebase-exploration"]
    Root --> Plan["合議を提案<br/>suggest-magi-planning"]
    Root --> Implement["実装を委任<br/>delegate-implementation"]
    Root --> Verify["検証を委任<br/>delegate-automated-checks"]
    Root --> UI["画面確認<br/>verify-ui-in-browser"]
    Root --> Review["差分レビュー<br/>review-code-changes"]
```

選択したスキルでは、その手順と完了条件に従う。\
例えば実装を委任した場合は、ユーザーが明示的に省略した場合を除き、統合した差分をレビューする。\
修正箇所の再確認は Root と同じモデル・推論レベルの `followup-reviewer` 1 体が担当し、要否・回数の目安は [再レビューの要否と範囲](references/review-followup.md) に従う。

| 役割 | Claude Code | Codex | Antigravity | OpenCode |
| --- | --- | --- | --- | --- |
| 設計・判断・進行（Root） | セッション選択モデル | セッション選択モデル | セッション選択モデル | セッション選択モデル（オーケストレーター専念） |
| 探索・編集・確認の委任 | Haiku（`max`） | Luna（`max`） | カスタムサブエージェント（探索・確認 `flash` / 実装 `pro`） | 外部 CLI（探索 Haiku `max` / 実装・検査 Luna `max`） |
| 実装レビュー（既定） | Opus（サブエージェント） | Astra（サブエージェント） | Neon（`agy` CLI） | Root 同モデル 1 体（`followup-reviewer`、他社 CLI 利用時は外部担当に切替） |
| フォローアップレビュー（修正箇所の確認） | Root 同モデル 1 体（`followup-reviewer`） | Root 同モデル 1 体（`followup-reviewer`） | Root 同モデル 1 体（`followup-reviewer`） | Root 同モデル 1 体（`followup-reviewer`） |

実装レビューの担当は Astra・Opus・Neon から選べる。\
追加担当として選んだ場合、Astra は `codex`、Opus は `claude`、Neon は `agy` で起動する。\
OpenCode ではログイン済みの外部 CLI があれば外部担当（最大 3 社）に任せ、外部 CLI が未設定・未ログインの場合のみ既定の `root`（`followup-reviewer` 1 体）で単体完結する（`root` と外部担当を混在させて 4 社目にすることはない）。

| レビュー担当の決め方 | 構成 | 設定・変更 |
| --- | --- | --- |
| **自動設定（推奨）** | 外部 CLI のログインを確認できた担当を選ぶ（Claude Code・Codex・Antigravity は自製品既定を含む。OpenCode は外部 CLI があれば外部担当のみ、0 件なら単体既定 `root`） | 初回導入時に自動作成。再検出は `configure-reviews` の `auto` を実行 |
| **手動設定** | 担当を 1 体以上選ぶ | `configure-reviews` の `save` で保存。以後の更新でも維持される |
| **既定担当のみ** | 上の表の各製品の既定担当 1 体でレビューする | 設定ファイルがないときの動作。`configure-reviews` の `reset` で戻せる |

設計レビュー用の `review-implementation-approach` とレビュー種別 `plan` の廃止後も、旧設定の `changes` はそのまま使える。\
担当を変更するときは `configure-reviews` の `save --changes <実装担当...>` で保存する。\
旧形式の `--plan` を併記すると警告が出て、`--changes` で指定した担当だけが保存される。

### 推論レベルとタイムアウトの決まり方

実装レビューの推論レベルと外部 CLI のタイムアウトは、Root の系統・推論レベルを内部ティア（`T1`〜`T6`）へ変換して決める（定義: [scripts/review_providers.py](scripts/review_providers.py)、委任・フォローアップ方針: [targets/agent-policies.toml](targets/agent-policies.toml)）。

| 内部ティア | Codex・Claude・その他 Gemini Root | Carbon Root | Neon Review | Opus Review | Astra Review | 外部 CLI タイムアウト |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `T1` | `low` | — | `low` | `low` | `low` | 5 分 |
| `T2` | `medium` | `low` | `medium` | `medium` | `medium` | 10 分 |
| `T3` | `high` | `medium` | `high` | `high` | `high` | 15 分 |
| `T4` | `xhigh` | — | `xhigh` | `xhigh` | `xhigh` | 20 分 |
| `T5` | `max` | `high` | `xhigh` | `max` | `max` | 30 分 |
| `T6` | `ultra` | — | `xhigh` | `max` | `ultra` | 30 分 |

表の `—` は該当ティアへの入力がないことを表す（Antigravity でモデル未指定時はその他 Gemini 扱い。Gemini 4 に `max`/`ultra` は未提供だが、指定された場合はその他 Gemini は表のとおり変換し、Carbon は `xhigh`/`max` を `T5`、`ultra` を `T6` として扱う）。\
OpenCode からの実装レビューおよび `magi-planning` は、Root のモデルや推論レベルに関わらず **`T3` 固定**（`review` / `magi` / `probe` で `--effort` を省略可、既定タイムアウト 15 分）として扱う。

## 導入後の開発フロー例

通常は Root が調査結果をもとに設計し、実装と検証を進める。\
有力案が複数残り、仕様やコードで決められず、後戻りが難しいときだけ、`suggest-magi-planning` が合議を一度提案する。\
辞退すれば通常の開発を続ける。

合議を開始するには Codex では `$magi-planning`、Claude Code・Antigravity・OpenCode では `/magi-planning` を明示指定する。\
提案に添えた争点と共有範囲を含む依頼文をそのまま送ってもよい。\
「はい」だけでは合議の準備や外部共有は始まらない。

| 依頼の内容 | 進め方 | モデルの実行回数 |
| --- | --- | --- |
| 課題・単一の提案・参考案 | 3 モデルが独立に調査・立案し、匿名化した 3 案を相互批評・投票する | 3 体 × 2 ラウンド |
| 具体的な 2 案以上を指定して比較 | 指定された案を直接批評・投票する | 3 体 × 1 ラウンド |
| 完了済みの立案を `--from-run` で指定 | 元の 3 案を匿名化して評決する | 3 体 × 1 ラウンド |

旧 `magi-vote` の機能を `magi-planning` に統合した。\
独立立案から始めた場合も、追加の指示を待たずに評決まで進む。\
評決後に Root が得票と根拠を照合して最終計画を一度だけ提示する。\
実装はユーザーの依頼を待ち、実装後はどちらのルートでも差分を採用方針と照らして確認する。

MAGI は既定（`standard`: Opus・Astra・Neon）のほか、`--profile deep` で上位モデル構成（Fable・Astra・Carbon）へ切り替えられる。\
計画立案と評決はそれぞれ 3 モデルが並列で行う。\
実装レビューの担当は設定で変わり、下図では 3 体を選んだ例を示す。

```mermaid
flowchart TD
    accTitle: 3 モデルが並列に取り組む計画立案・評決・実装レビュー
    accDescr {
        通常は Root が設計する。有力案が複数残り、仕様やコードで決められず後戻りが難しい場合だけ合議を一度提案する。
        magi-planning を明示指定すると Opus・Astra・Neon が並列に調査・立案し、匿名化した 3 案を評決する。
        複数案の直接比較や完了済みの立案を指定した場合は評決から始める。各案を 3 モデルが並列に批評・投票し、Root が得票と根拠を照合して最終計画をまとめる。deep では Fable・Astra・Carbon が参加する。
        合議後はユーザーの実装依頼を待つ。この例では実装・検証後に Opus・Astra・Neon が同じ差分を並列レビューし、Root が指摘を判断する。
    }

    classDef claude fill:#fce5d7,stroke:#c76c39,color:#602c13
    classDef gpt fill:#d9f2ea,stroke:#34856e,color:#114c3e
    classDef gemini fill:#e1ebff,stroke:#557acb,color:#1d3d79

    Start(["依頼・調査"]) --> Route{"設計の進め方"}
    Route -- "通常" --> Plan["Root が設計"]
    Route -- "複数案に決め手がなく<br/>後戻りが難しい" --> Offer["suggest-magi-planning<br/>合議を提案"]
    Offer -- "辞退" --> Plan
    Offer -- "ユーザーが明示指定" --> Magi
    Route -- "直接指定" --> Magi
    Magi{"magi-planning<br/>入力の種類"}
    Magi -- "課題・参考案" --> MagiPlan["① 独立立案<br/>3 モデルが調査・立案"]
    P1["Opus<br/>deep: Fable"]:::claude
    P2["Astra"]:::gpt
    P3["Neon<br/>deep: Carbon"]:::gemini
    MagiPlan --> P1 & P2 & P3
    P1 & P2 & P3 --> Anonymous["3 案の完了を確認・匿名化"]

    MagiVote["② 評決<br/>3 モデルが批評・投票"]
    V1["Opus<br/>deep: Fable"]:::claude
    V2["Astra"]:::gpt
    V3["Neon<br/>deep: Carbon"]:::gemini
    Anonymous --> MagiVote
    Magi -- "複数案を直接比較<br/>または --from-run" --> MagiVote
    MagiVote --> V1 & V2 & V3
    V1 & V2 & V3 --> Tally["Root が得票と根拠を照合し<br/>最終計画をまとめる"]

    Tally --> Decide["計画提示・ユーザー確認"]
    Plan --> Implement["実装・検証"]
    Decide -- "実装依頼" --> Implement
    Implement --> DiffGate["review-code-changes<br/>並列レビュー（3 体の例）"]
    C1["Opus<br/>Claude"]:::claude
    C2["Astra<br/>GPT"]:::gpt
    C3["Neon<br/>Gemini"]:::gemini
    DiffGate --> C1 & C2 & C3
    C1 & C2 & C3 --> Judge{"Root が指摘を判断"}
    Judge -- "方針を見直す" --> Route
    Judge -- "問題なし" --> Done(["結果を報告"])
```

## 導入と更新

1 製品だけでも複数環境同時でも導入でき、追加導入しても他製品のリンクは維持される（複数指定例: `--claude --codex`）。

| 導入対象 | 導入（ターミナル） | 導入後の確認 | 更新 |
| --- | --- | --- | --- |
| 全製品（一括） | `scripts/link-skills.sh --all` | 各製品で `check-skills` | 各製品で `update-skills` |
| Claude Code | `scripts/link-skills.sh --claude` | `/check-skills` | `/update-skills` |
| Codex | `scripts/link-skills.sh --codex` | `$check-skills` | `$update-skills` |
| Antigravity | `scripts/link-skills.sh --antigravity` | `/check-skills` | `/update-skills` |
| OpenCode | `scripts/link-skills.sh --opencode` | `/check-skills` | `/update-skills` |

- **導入**: リポジトリのルートで導入コマンドを実行し、新しいチャットで `check-skills` を呼んでリンクや外部 CLI の認証を確認する。
- **更新**: 進行中の作業を終えてからチャットで `update-skills` を呼ぶと、最新版の取り込み・導入済み全製品の再リンク・呼び出し元製品の導入確認までをまとめて行う。
- **解除**: ターミナルで `scripts/link-skills.sh --unlink --<製品>`（全解除は `--unlink --all`）を実行する。

導入・更新時は設定ファイル未作成の製品のみログイン済み CLI からレビュー担当を自動作成し（既存設定は維持。再検出・上書きは `configure-reviews` の `auto` を実行）、グローバルやプロジェクトの指示ファイルは変更しない。\
`check-skills` と自動設定は推論を実行しないため、実際の応答確認には `configure-reviews` の接続確認（`probe`）を使う。

<details>
<summary>OpenCode 利用時の注意（外部送信・並列抑止・ロールバック）</summary>

- **外部プロバイダへの送信**: OpenCode でローカル LLM を使っていても、委任（調査・実装・検査）・外部 CLI 担当によるレビュー・MAGI の対象コード・差分・ログは外部 CLI（Anthropic / OpenAI / Google）へ送信される。\
  秘密情報を含めないこと。\
  導入直後は `agent-skills delegate` を常時許可にせず、都度承認で使うことを推奨する。
- **ローカル並列稼働の抑制**: OpenCode のローカル稼働は原則「Root 1 体＋サブエージェント最大 1 体（`followup-reviewer`）」に抑える。\
  組み込みサブエージェント（`explore`・`general`）の起動も設定で確実に抑止したい場合は、ユーザー自身の `opencode.jsonc` に次のような `permissions` を追記する（導入スクリプトはユーザー設定を変更しない）。

```jsonc
{
  "permissions": [
    { "action": "subagent", "resource": "explore", "effect": "deny" },
    { "action": "subagent", "resource": "general", "effect": "deny" }
  ]
}
```

- **旧版へのロールバック**: OpenCode 未対応の旧コミットへ戻す場合は、`cli.json` の未知製品エラーで他製品の `agent-skills` CLI が止まるのを防ぐため、先に `scripts/link-skills.sh --unlink --opencode` を実行してから checkout を戻す。

</details>

<details>
<summary>ターミナルでの更新とトラブル対処</summary>

既定ブランチのメイン checkout で実行する（`--installed` は導入済み全製品を一括更新、`--all` は未導入製品も含めて全登録製品を導入・更新する）。

```bash
bash scripts/update-skills.sh --installed  # 単一製品基準は --claude / --codex / --antigravity / --opencode、全製品は --all
```

| 症状 | 対処 |
| --- | --- |
| スキルが表示されない | 新しいセッションを開くか、アプリを再起動する。Antigravity CLI では `/skills reload` も使える |
| Codex・Antigravity・OpenCode で `agent-skills` が見つからない | 導入時の警告に表示されたディレクトリを `PATH` に追加する。既定の配置で zsh を使う場合は `~/.zshenv` に `export PATH="$HOME/.local/bin:$PATH"` を追加する |
| Antigravity・OpenCode が別のスキルを読む | `~/.agents/skills/` や互換パス（`~/.claude/skills/`）に配布スキルと同名の項目がある場合は内容を確認して整理する |

</details>

<details>
<summary>使う機能ごとの前提を確認する</summary>

#### 自動のレビュー・委任で使う前提

| 前提 | 使う場面 |
| --- | --- |
| Astra・Luna を指定できるサブエージェント | Codex の実装レビュー（Astra）と探索・実装・確認の委任 |
| Google AI Ultra の個人アカウントでログイン済みの [`agy`](https://antigravity.google/docs/getting-started)（v1.5.24 で現行動作確認） | Antigravity の Neon レビュー |
| Opus を利用できる Claude Code | Claude Code の実装レビュー（Opus） |
| `perl`・Python 3 | Claude Code の Haiku への実装委任（`perl` は macOS 標準同梱） |
| `opencode` CLI | OpenCode でのスキル実行・導入確認 |
| ログイン済みの Claude Code CLI（`claude`）・Codex CLI（`codex`） | OpenCode の外部委任（探索=Haiku `max`、実装・検査=Luna `max`） |
| Git・Python 3.9 以降（macOS は Homebrew 版 `git` 推奨） | 4 製品のレビュー、実装・確認の委任、一括整備 |

#### スキル固有の前提

| 前提 | 使う場面 |
| --- | --- |
| 追加担当の CLI・認証（Claude Code CLI / Codex CLI / `agy`） | 複数モデル並列レビューの接続確認と実行 |
| 参加する 3 モデルの経路（Claude Code CLI / Codex CLI / `agy` の 3 社）の認証と対象モデル（既定 `standard` は `agy` 上の Neon、`--profile deep` は Carbon。Claude Code・Codex では自社分のみネイティブサブエージェントを併用） | `magi-planning` の 3 モデル合議 |
| Python 3.11 以降 | 原稿からの配布物生成・照合、description チェック、テスト実行 |
| Python 3.9 以降 | `magi-planning`、`rename-files`、専用 CLI（`agent-skills`）の配置・実行・診断 |
| `gh` のログイン | `list-github-todos`、`suggest-next-step` の PR 確認、CI ログ確認 |
| 操作可能なブラウザ（Antigravity CLI は Chrome、OpenCode はブラウザ操作 MCP 等） | `verify-ui-in-browser` |
| macOS・Linux（WSL を含む）、並行委任用の Git 作業ツリー | `delegate-implementation` の worktree 補助 |
| `git sparse-checkout check-rules` | sparse checkout 環境での単独更新 |

</details>

<details>
<summary>リンク先・環境変数・導入オプション</summary>

#### リンク先と同名ファイルの扱い

| 製品 | スキル | サブエージェント |
| --- | --- | --- |
| Claude Code | `~/.claude/skills/` | `~/.claude/agents/` |
| Codex | `~/.codex/skills/` | `~/.codex/agents/` |
| Antigravity | `~/.gemini/config/skills/` | `~/.gemini/config/agents/` |
| OpenCode | `~/.config/opencode/skills/` | `~/.config/opencode/agents/` |

Codex・Antigravity・OpenCode では `~/.local/bin/agent-skills` からこのリポジトリの `scripts/agent-skills` にリンクする。\
Codex のサブエージェント（`~/.codex/agents/*.toml`）のみ、シンボリックリンクではなく管理ヘッダー付きの実ファイルコピーとして配置する。\
リンク先を保つため、導入には追加の worktree を避け、メイン checkout を使う。

- 既存の同名ファイル・手動編集した管理コピー・管理外リンク・管理元（`.agent-skills-root`）を確認できない生存リンクは保持する（リンク切れの自管理形式リンクは再リンク・回収対象。専用 CLI の入口で競合した場合は停止、それ以外はスキップ）。\
  退避して置き換える場合は `--backup-replace` を付ける。
- 導入済み全製品の再リンクは `--installed` を使い、CLI 対象製品（Codex・Antigravity・OpenCode）が 0 件になる解除時だけ自管理の `agent-skills` リンクと `cli.json` も解除する。
- 非既定ブランチ・未コミット変更・追加の worktree からの導入は警告付きで続行する。\
  `configure-reviews` の `auto` で追加担当のログイン状態を判定できない場合は、既に選んでいた担当を維持する。

#### 環境変数

| 環境変数 | 変更する場所・対象 |
| --- | --- |
| `CLAUDE_CONFIG_DIR` | Claude Code のスキル・サブエージェント |
| `CODEX_HOME` | Codex のスキル・サブエージェント |
| `AGENT_SKILLS_BIN_DIR` | 専用 CLI の入口 |
| `XDG_CONFIG_HOME` | OpenCode のスキル・サブエージェント、専用 CLI とレビューの設定 |
| `XDG_CACHE_HOME` | `agy` のモデル一覧キャッシュ |
| `XDG_STATE_HOME` | `--backup-replace` の退避先 |
| `AGENT_SKILLS_PYTHON` | 導入・更新・導入確認で探索する Python 候補（要求バージョンを満たす範囲で優先。専用 CLI は `cli.json` の `python_bin` を使用） |
| `DELEGATE_IMPL_LINK_DIRS` | 実装委任の worktree 作成時にリンクする依存ディレクトリ名（`:` 区切りで既定一覧を置換） |

#### 一部だけチェックアウトしている場合（sparse checkout）

導入前に利用する製品の配布物を展開する。\
複数製品を導入する場合は、利用する全製品の `dist/<製品>` を展開しておく。

| 導入先 | コマンド |
| --- | --- |
| Claude Code | `git sparse-checkout add scripts dist/claude-code` |
| Codex | `git sparse-checkout add scripts dist/codex` |
| Antigravity | `git sparse-checkout add scripts dist/antigravity` |
| OpenCode | `git sparse-checkout add scripts dist/opencode` |

non-cone 形式ではルートの管理ファイルも指定する（Codex の例）。

```bash
git sparse-checkout add '/.agent-skills-root' '/.gitignore' '/scripts/' '/dist/targets.tsv' '/dist/cli-targets.txt' '/dist/codex/'
```

</details>

<details>
<summary>専用 CLI の実行許可と復旧（Codex・Antigravity・OpenCode）</summary>

#### 実行許可を設定する

サブコマンドごとに許可を設定すると、承認待ちを減らせる。\
更新時に既存の実行許可は変わらないため、`agent-skills magi` を常時許可していた場合は個別承認への切り替えを推奨する。

| 製品 | 許可するコマンドの指定方法 |
| --- | --- |
| Codex | `prefix_rule(pattern=["agent-skills", "<サブコマンド>"], decision="allow")` |
| Antigravity | `command(agent-skills <サブコマンド>)` |
| OpenCode | 指定方法は未確認のため、確認できるまでは下表の目安によらず個別承認を推奨 |

| サブコマンド | 主な副作用・外部起動 | 常時許可の目安 |
| --- | --- | --- |
| `agent-skills review` | `artifacts/review-*/` 記録、`run` / `exec` 時に外部 CLI（`agy`・`codex`・`claude`）を起動（`exec --prepare-only` で事前確認可） | 推奨 |
| `agent-skills magi` | `artifacts/magi-*/` 記録、`exec --prepare-only` 時に外部 CLI 認証と `agy models` を照会（`agy models` のキャッシュを更新する場合がある）、`run` / `exec` 時に外部 CLI（`agy`・`codex`・`claude`）を起動 | **個別承認を推奨** |
| `agent-skills configure-reviews` | レビュー設定 JSON の読取・保存・復帰、外部 CLI のログイン・疎通確認 | 推奨 |
| `agent-skills worktree` | `artifacts/delegate-implementation/` 配下の worktree 操作（Codex 専用） | 推奨 |
| `agent-skills delegate` | 外部 CLI（`claude`・`codex`）経由の探索・実装・検査委任と隔離 worktree 操作（OpenCode 専用） | **個別承認を推奨** |
| `agent-skills check-skills` | 配布物とリンクの診断、外部 CLI でのログイン状態やモデル一覧の照会（`agy models` のキャッシュを更新する場合がある） | 推奨 |
| `agent-skills list-github-todos` | `gh api graphql` の読み取り | 任意 |
| `agent-skills git-pr-state` | `git`・`gh pr view` の読み取り | 任意 |
| `agent-skills update-skills` | メイン checkout の `git fetch` / `merge --ff-only` と導入済み全製品の再同期 | **常時許可しない（個別承認）** |
| `agent-skills rename-run` | `artifacts/rename-files/` 配下に実行フォルダを作成 | 個別承認推奨 |

#### 旧バージョンに戻す

1. checkout を戻す前に、現在の版で `scripts/link-skills.sh --unlink --all` を実行して新配置（`~/.codex/skills/` 等）の自管理リンクを解除する。
2. checkout を戻し、専用 CLI のリンク先を `readlink "${AGENT_SKILLS_BIN_DIR:-$HOME/.local/bin}/agent-skills"` で確認する。
3. 対象 checkout の `scripts/agent-skills` または旧ランタイムの `${XDG_DATA_HOME:-$HOME/.local/share}/agent-skills/runtime/current/bin/agent-skills` を指す場合だけ、入口のリンクを外す。\
   解除した場合だけ `~/.config/agent-skills/cli.json`（`XDG_CONFIG_HOME` が絶対パスならその配下の `agent-skills/cli.json`）を削除する。\
   旧ランタイムを使っていた場合は `runtime` が実ディレクトリで `current` がリンクのときだけ、そのリンクを外す。\
   管理外のファイルや別の checkout を指すリンクは変更せず、ここで止める。
4. 戻した版の導入コマンドを実行し、`agent-skills version` と `check-skills` で確認する。\
   必要に応じて `${XDG_STATE_HOME:-$HOME/.local/state}/agent-skills/backup/` から退避したファイルを復元し、`configure-reviews` でレビュー担当を再設定する。

</details>

## パッシブスキル

作業の内容や段階に応じて、エージェントが自動で使うスキルを選ぶ。

### 開発系

| スキル | エージェント | できること | 使う場面 |
| --- | --- | --- | --- |
| delegate-codebase-exploration | [Claude Code](dist/claude-code/skills/delegate-codebase-exploration/SKILL.md)・[Codex](dist/codex/skills/delegate-codebase-exploration/SKILL.md)・[Antigravity](dist/antigravity/skills/delegate-codebase-exploration/SKILL.md)・[OpenCode](dist/opencode/skills/delegate-codebase-exploration/SKILL.md) | 定義・呼び出し元・既存パターンの広い探索を任せる | 複数ファイル・広範囲の調査 |
| suggest-magi-planning | [Claude Code](dist/claude-code/skills/suggest-magi-planning/SKILL.md)・[Codex](dist/codex/skills/suggest-magi-planning/SKILL.md)・[Antigravity](dist/antigravity/skills/suggest-magi-planning/SKILL.md)・[OpenCode](dist/opencode/skills/suggest-magi-planning/SKILL.md) | 合議の必要性を判断し、理由と呼び出し方を案内する | 有力案が複数残り、判断の根拠が足りず後戻りが難しいとき |
| delegate-implementation | [Claude Code](dist/claude-code/skills/delegate-implementation/SKILL.md)・[Codex](dist/codex/skills/delegate-implementation/SKILL.md)・[Antigravity](dist/antigravity/skills/delegate-implementation/SKILL.md)・[OpenCode](dist/opencode/skills/delegate-implementation/SKILL.md) | コードや文書の編集を実装担当に任せる | 要件・範囲・確認方法が決まったまとまった編集 |
| delegate-automated-checks | [Claude Code](dist/claude-code/skills/delegate-automated-checks/SKILL.md)・[Codex](dist/codex/skills/delegate-automated-checks/SKILL.md)・[Antigravity](dist/antigravity/skills/delegate-automated-checks/SKILL.md)・[OpenCode](dist/opencode/skills/delegate-automated-checks/SKILL.md) | テスト・lint・ビルド・CI 出力の確認を任せる | テスト全体・複数検査・長い失敗ログの確認 |
| verify-ui-in-browser | [Claude Code](dist/claude-code/skills/verify-ui-in-browser/SKILL.md)・[Codex](dist/codex/skills/verify-ui-in-browser/SKILL.md)・[Antigravity](dist/antigravity/skills/verify-ui-in-browser/SKILL.md)・[OpenCode](dist/opencode/skills/verify-ui-in-browser/SKILL.md) | ブラウザで画面の表示や操作を確かめる | Web アプリの表示・遷移・入力が変わるとき |
| review-code-changes | [Claude Code](dist/claude-code/skills/review-code-changes/SKILL.md)・[Codex](dist/codex/skills/review-code-changes/SKILL.md)・[Antigravity](dist/antigravity/skills/review-code-changes/SKILL.md)・[OpenCode](dist/opencode/skills/review-code-changes/SKILL.md) | 設定した担当が差分を独立して読み、不具合・回帰や既存設計との整合を確認する | 動作・説明の意味や構造が変わる変更の完了報告・コミット・PR の前 |

## アクティブスキル

使いたいスキルを選び、Claude Code・Antigravity・OpenCode では `/スキル名`、Codex では `$スキル名` で呼び出す。

### リファクタリング系

| 工程 | スキル | エージェント | できること |
| --- | --- | --- | --- |
| 1〜6 | refactor-codebase | [Claude Code](dist/claude-code/skills/refactor-codebase/SKILL.md)・[Codex](dist/codex/skills/refactor-codebase/SKILL.md)・[Antigravity](dist/antigravity/skills/refactor-codebase/SKILL.md)・[OpenCode](dist/opencode/skills/refactor-codebase/SKILL.md) | 6 工程を順に実施し、変更前後の検証と差分レビューの結果を報告する |
| 1 | align-architecture | [Claude Code](dist/claude-code/skills/align-architecture/SKILL.md)・[Codex](dist/codex/skills/align-architecture/SKILL.md)・[Antigravity](dist/antigravity/skills/align-architecture/SKILL.md)・[OpenCode](dist/opencode/skills/align-architecture/SKILL.md) | 既存の設計方針から外れた責務や依存を直す |
| 2 | simplify-code | [Claude Code](dist/claude-code/skills/simplify-code/SKILL.md)・[Codex](dist/codex/skills/simplify-code/SKILL.md)・[Antigravity](dist/antigravity/skills/simplify-code/SKILL.md)・[OpenCode](dist/opencode/skills/simplify-code/SKILL.md) | 過剰な抽象化や未使用コードを取り除く |
| 3 | restructure-code | [Claude Code](dist/claude-code/skills/restructure-code/SKILL.md)・[Codex](dist/codex/skills/restructure-code/SKILL.md)・[Antigravity](dist/antigravity/skills/restructure-code/SKILL.md)・[OpenCode](dist/opencode/skills/restructure-code/SKILL.md) | 責務の混在や重複を整理する |
| 4 | refine-tests | [Claude Code](dist/claude-code/skills/refine-tests/SKILL.md)・[Codex](dist/codex/skills/refine-tests/SKILL.md)・[Antigravity](dist/antigravity/skills/refine-tests/SKILL.md)・[OpenCode](dist/opencode/skills/refine-tests/SKILL.md) | 検出力を落とさずにテストを整理する |
| 5 | reorder-declarations | [Claude Code](dist/claude-code/skills/reorder-declarations/SKILL.md)・[Codex](dist/codex/skills/reorder-declarations/SKILL.md)・[Antigravity](dist/antigravity/skills/reorder-declarations/SKILL.md)・[OpenCode](dist/opencode/skills/reorder-declarations/SKILL.md) | 挙動を変えずに宣言を並べ替える |
| 6 | sync-docs | [Claude Code](dist/claude-code/skills/sync-docs/SKILL.md)・[Codex](dist/codex/skills/sync-docs/SKILL.md)・[Antigravity](dist/antigravity/skills/sync-docs/SKILL.md)・[OpenCode](dist/opencode/skills/sync-docs/SKILL.md) | 文書の内容を現在の実装に合わせる |

### MAGI 系

| スキル | エージェント | できること |
| --- | --- | --- |
| magi-planning | [Claude Code](dist/claude-code/skills/magi-planning/SKILL.md)・[Codex](dist/codex/skills/magi-planning/SKILL.md)・[Antigravity](dist/antigravity/skills/magi-planning/SKILL.md)・[OpenCode](dist/opencode/skills/magi-planning/SKILL.md) | 3 モデルの独立立案や指定された候補案を相互批評・投票し、最小限の実装計画にまとめる |

### 導入系

| スキル | エージェント | できること |
| --- | --- | --- |
| check-skills | [Claude Code](dist/claude-code/skills/check-skills/SKILL.md)・[Codex](dist/codex/skills/check-skills/SKILL.md)・[Antigravity](dist/antigravity/skills/check-skills/SKILL.md)・[OpenCode](dist/opencode/skills/check-skills/SKILL.md) | コマンド・認証・リンクなど、スキルを使う前提を確認する |
| update-skills | [Claude Code](dist/claude-code/skills/update-skills/SKILL.md)・[Codex](dist/codex/skills/update-skills/SKILL.md)・[Antigravity](dist/antigravity/skills/update-skills/SKILL.md)・[OpenCode](dist/opencode/skills/update-skills/SKILL.md) | スキル集を更新し、導入済み全環境のリンクを整えて導入状態を確認する |

### 設定系

| スキル | エージェント | できること |
| --- | --- | --- |
| configure-reviews | [Claude Code](dist/claude-code/skills/configure-reviews/SKILL.md)・[Codex](dist/codex/skills/configure-reviews/SKILL.md)・[Antigravity](dist/antigravity/skills/configure-reviews/SKILL.md)・[OpenCode](dist/opencode/skills/configure-reviews/SKILL.md) | ログイン済み CLI からの自動設定や応答確認をもとに、今後の実装レビューの担当を保存する |

### 補助系

| スキル | エージェント | できること |
| --- | --- | --- |
| polish-instructions | [Claude Code](dist/claude-code/skills/polish-instructions/SKILL.md)・[Codex](dist/codex/skills/polish-instructions/SKILL.md)・[Antigravity](dist/antigravity/skills/polish-instructions/SKILL.md)・[OpenCode](dist/opencode/skills/polish-instructions/SKILL.md) | 更新したスキルや指示文書の矛盾・過剰な指示・否定だけの記述を見直して仕上げる |
| suggest-next-step | [Claude Code](dist/claude-code/skills/suggest-next-step/SKILL.md)・[Codex](dist/codex/skills/suggest-next-step/SKILL.md)・[Antigravity](dist/antigravity/skills/suggest-next-step/SKILL.md)・[OpenCode](dist/opencode/skills/suggest-next-step/SKILL.md) | 進捗から次の作業を一つ提案する |
| list-github-todos | [Claude Code](dist/claude-code/skills/list-github-todos/SKILL.md)・[Codex](dist/codex/skills/list-github-todos/SKILL.md)・[Antigravity](dist/antigravity/skills/list-github-todos/SKILL.md)・[OpenCode](dist/opencode/skills/list-github-todos/SKILL.md) | 自分が対応する GitHub の Issue・PR・メンションを一覧にする |

### 雑務系

| スキル | エージェント | できること |
| --- | --- | --- |
| rename-files | [Claude Code](dist/claude-code/skills/rename-files/SKILL.md)・[Codex](dist/codex/skills/rename-files/SKILL.md)・[Antigravity](dist/antigravity/skills/rename-files/SKILL.md)・[OpenCode](dist/opencode/skills/rename-files/SKILL.md) | 内容に合わせてファイルを `YYYY-MM-DD_名前.拡張子` に改名する |

## スキルを変更する

### 編集元を選ぶ

```mermaid
flowchart LR
    accTitle: 原稿からスキルを導入するまで
    accDescr {
        共通の原稿と製品別の定義から dist/ に配布物を生成する。
        4 製品は、メイン checkout の配布物へのリンクからスキルを読み込む。
    }
    Common["skills/ などの共通原稿・資料"] --> Dist["dist/ に配布物を生成"]
    Targets["targets/ の製品別定義"] --> Dist
    Dist -- "リンク" --> Agents["Claude Code・Codex・Antigravity・OpenCode"]
```

| 変更するもの | 編集元 |
| --- | --- |
| 各製品に共通の説明・目的・手順・呼び出し区分 | [skills/](skills/) の各 `definition.md` |
| 一つのスキルで使う処理・資料 | `skills/<名前>/{scripts,references,assets}/` |
| 複数スキルで使う判断基準・処理 | [references/](references/)・[scripts/](scripts/) |
| 製品固有のスキル実行手順 | `targets/<製品>/skills/<名前>/execution.md` |
| 製品固有の引数・表示・許可ツール | `targets/<製品>/skills/<名前>/settings.toml` |
| 製品の配置・サブエージェント | [Claude Code](targets/claude-code/)・[Codex](targets/codex/)・[Antigravity](targets/antigravity/)・[OpenCode](targets/opencode/) |
| サブエージェントのモデル・推論レベル方針 | `targets/agent-policies.toml` |

定義の項目と資材の配置ルールは [作成・変更ルール](AGENTS.md) を参照する。

<details>
<summary>配布物と実行記録の扱い</summary>

[dist/](dist/) の配布物は Git で追跡する。\
実行記録はメイン checkout の `artifacts/<スキル名>/<製品>/`（製品に依らないスキルは `artifacts/<スキル名>/`）に保存する。\
MAGI は工程ごとに内部の種別と保存先を立案（`planning`、`artifacts/magi-planning/`）と評決（`vote`、`artifacts/magi-vote/`）に分けている。

</details>

### 配布物を生成・確認する

全体を展開した checkout で Python 3.11 以降を使い、配布物を再生成してからテストする。\
配布物の照合と説明文の検査には [CI](.github/workflows/check-skills.yml) と同じ `--strict` を付け、警告もエラーとして扱う。\
確認が通ったら原稿と配布物を一緒にコミットする。

```bash
python3 scripts/build-skills.py --write
python3 scripts/build-skills.py --check --strict
scripts/check-descriptions.sh --strict
python3 -B scripts/run-tests.py
git diff --check
```

<details>
<summary>配布先を追加する</summary>

[Claude Code](targets/claude-code/target.toml) や [Codex](targets/codex/target.toml) と同じ形式で `targets/<製品>/target.toml` と `targets/<製品>/skills/<名前>/execution.md` を追加する。\
サブエージェントを使う場合は `targets/<製品>/agents/` に定義本体を置き、`targets/agent-policies.toml` に方針（`fixed` / `inherit` / `root_mapped`）を登録する。\
ただし現行の `scripts/build-skills.py` は `claude-code`・`codex`・`antigravity`・`opencode` の 4 形式（`root_mapped` は `claude-code`・`codex` のみ）に対応しているため、新しい製品形式を追加する場合は `scripts/safe_env.py`・`scripts/review_config.py`・`scripts/review_providers.py`・`scripts/check_skills.py`・`scripts/link-skills.sh`・`scripts/build-skills.py` の定義と描画・検証処理も合わせて拡張する。\
必要に応じて `scripts/cli_manifest.py`・`scripts/magi.py`・`scripts/update-skills.sh`・`scripts/worktree.py` の製品別定義・分岐も確認する。

</details>

## 関連情報

| 知りたいこと | 参照先 |
| --- | --- |
| 配置・呼び出し設定・変更時の確認 | [スキルの追加・変更ルール](AGENTS.md) |
| 各環境のレビュー・リファクタリング・PR の判断基準 | [共通の判断基準](references/) |
| Codex で監査結果を GitHub Issue にまとめ、判断が残った項目を Claude Code で再確認する手順 | [セキュリティ監査スキル](https://github.com/nir-nmttg/security-audit-workflow) |
| ディレクトリの責務・設計意図・注意点を README に残す方法 | [README を設計判断の記録に使う例](https://gist.github.com/nir-nmttg/84d8e13fa9904cbfe56d05b1a7e90970) |
| 利用・改変・配布の条件 | [MIT License](LICENSE) |
