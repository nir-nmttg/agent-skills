# agent-skills

Claude Code・Codex・Antigravity・OpenCode で使える開発支援スキル集。\
調査・実装・テストを分担し、複数のモデルで設計案を比較したり、同じ差分を独立にレビューしたりできる。

[開発フロー図](#導入後の開発フロー例) · [導入と更新](#導入と更新) · [スキルの選び方](#スキルの選び方) · [レビュー担当](#委任とレビューの担当) · [MAGI](#magi-で設計案を比較する) · [スキルの変更](#スキルを変更する)

## 導入と更新

Git と Python 3.9 以降を用意する。\
導入後もこのフォルダからスキルを読み込むため、継続して使える場所にクローンする。

```bash
git clone https://github.com/nir-nmttg/agent-skills.git
cd agent-skills
```

ターミナルで使う製品の導入コマンドを実行する。\
続いて**新しいチャット**で `check-skills` を呼び、リンクと認証を確認する。

| 製品 | 導入コマンド | チャットで確認 | チャットで更新 |
| --- | --- | --- | --- |
| Claude Code | `scripts/link-skills.sh --claude` | `/check-skills` | `/update-skills` |
| Codex | `scripts/link-skills.sh --codex` | `$check-skills` | `$update-skills` |
| Antigravity | `scripts/link-skills.sh --antigravity` | `/check-skills` | `/update-skills` |
| OpenCode | `scripts/link-skills.sh --opencode` | `/check-skills` | `/update-skills` |

- **複数製品**は `scripts/link-skills.sh --claude --codex` のように併記できる。\
  全製品を導入する場合は `scripts/link-skills.sh --all` を使う。
- **更新**は作業を終えてから、いずれかの製品で `update-skills` を一度呼ぶ。\
  最新版を取り込み、導入済み全製品を再リンクし、呼び出した製品の導入状態を確認する。
- **解除**はリポジトリのルートで `scripts/link-skills.sh --unlink --codex` のように製品を指定する。\
  全製品を解除する場合は `scripts/link-skills.sh --unlink --all` を使う。

> [!IMPORTANT]
> 導入時にログイン済みの外部 CLI がレビュー担当に加わることがある。\
> 差分の共有先を絞るには、作業を始める前に [`configure-reviews` でレビュー担当を指定](#委任とレビューの担当)する。\
> 外部 CLI を使うレビュー・委任・MAGI では、対象のコードや差分、ログが外部サービスに送信される。\
> OpenCode でローカルモデルを使う場合も、共有範囲を確認し、秘密情報を除いておく。

<details>
<summary>使う機能ごとの前提を確認する</summary>

### 自動のレビュー・委任で使う前提

| 製品 | 必要な環境 |
| --- | --- |
| Claude Code | Opus と Haiku が使える Claude Code、実装委任には `perl` と Python 3 |
| Codex | Astra と Luna を指定できるサブエージェント |
| Antigravity | Neon レビューには Google AI Ultra の個人アカウントでログインした [`agy`](https://antigravity.google/docs/getting-started) |
| OpenCode | `opencode`、探索の委任にはログイン済みの `claude`、実装・検査の委任にはログイン済みの `codex` |

### スキル固有の前提

| 機能 | 必要な環境 |
| --- | --- |
| 外部担当を加えたレビュー | 追加する担当の CLI にログイン済み（Astra は `codex`、Opus は `claude`、Neon は `agy`） |
| `magi-planning` | [選んだ構成](#magi-で設計案を比較する)の 3 モデルを利用できること。Claude Code・Codex では自社モデルをサブエージェントで呼び、他の担当は各社の CLI を使う |
| `delegate-implementation` の並行作業 | macOS または Linux（WSL を含む）と Git worktree |
| `verify-ui-in-browser` | 操作できるブラウザ（Antigravity CLI は Chrome、OpenCode はブラウザ操作 MCP など） |
| GitHub のタスク・PR・CI ログの確認 | ログイン済みの `gh` |
| sparse checkout での単独更新 | `git sparse-checkout check-rules` |
| 配布物の生成・照合、説明文の検査、テスト | Python 3.11 以降 |

</details>

<details>
<summary>スキルが表示されないとき・ターミナルで更新するとき</summary>

| 状況 | 対処 |
| --- | --- |
| スキルが表示されない | 新しいチャットを開くかアプリを再起動する。Antigravity CLI では `/skills reload` も使える |
| `agent-skills` が見つからない | 導入時の警告にあるディレクトリを `PATH` に追加する。既定の配置で zsh を使う場合は `~/.zshenv` に `export PATH="$HOME/.local/bin:$PATH"` を追加する |
| Antigravity・OpenCode が別のスキルを読む | `~/.agents/skills/` や `~/.claude/skills/` に同名のスキルがないか確認する |
| チャットから更新できない | メインの checkout を既定ブランチに切り替え、`bash scripts/update-skills.sh --installed` で導入済み全製品を更新する |
| リンクだけを張り直したい | `scripts/link-skills.sh --installed` を実行する |

</details>

<details>
<summary>配置先・同名ファイル・環境変数・sparse checkout</summary>

導入・更新・解除では、グローバルやプロジェクトの指示ファイルを変更しない。\
スキルとサブエージェントはシンボリックリンクで配置し、Codex のサブエージェントだけは管理ヘッダー付きのファイルをコピーする。

| 製品 | スキル | サブエージェント |
| --- | --- | --- |
| Claude Code | `~/.claude/skills/` | `~/.claude/agents/` |
| Codex | `~/.codex/skills/` | `~/.codex/agents/` |
| Antigravity | `~/.gemini/config/skills/` | `~/.gemini/config/agents/` |
| OpenCode | `~/.config/opencode/skills/` | `~/.config/opencode/agents/` |

- 別の製品を追加しても導入済み製品のリンクは維持される。
- 既存の同名ファイル、手動編集した管理コピー、管理外のリンクは保持する。\
  退避して置き換える場合だけ導入コマンドに `--backup-replace` を付ける。
- Codex・Antigravity・OpenCode は `~/.local/bin/agent-skills` を `scripts/agent-skills` にリンクする。\
  この 3 製品をすべて解除すると、自動配置した CLI のリンクと `cli.json` も削除する。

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

**sparse checkout** では、導入前に `scripts` と使う全製品の配布物（`dist/claude-code`・`dist/codex`・`dist/antigravity`・`dist/opencode`）を展開する。\
Codex の場合は次のうち、利用中の形式に合うコマンドを実行する。

```bash
# cone
git sparse-checkout add scripts dist/codex

# non-cone
git sparse-checkout add '/.agent-skills-root' '/.gitignore' '/scripts/' '/dist/targets.tsv' '/dist/cli-targets.txt' '/dist/codex/'
```

</details>

<details>
<summary>専用 CLI の実行許可と OpenCode の並列実行</summary>

実行許可はサブコマンドごとに設定でき、更新後も維持される。\
OpenCode では個別承認を推奨する。

| サブコマンド | 主な処理 |
| --- | --- |
| `review`・`magi` | 資料と回答の保存、外部 CLI の起動。`magi` は準備段階でも認証とモデル一覧を照会する |
| `configure-reviews`・`check-skills` | ログイン状態やモデルの確認。`configure-reviews` は設定変更や実際の応答確認も行う |
| `worktree`（Codex）・`delegate`（OpenCode） | 作業ツリーの操作。`delegate` は外部 CLI にも作業を依頼する |
| `list-github-todos`・`git-pr-state` | GitHub や Git の情報の読み取り |
| `rename-run` | `artifacts/rename-files/` に実行フォルダを作成 |
| `update-skills` | Git で最新版を取り込み、リンクを再同期 |

`update-skills` は毎回承認し、`magi`・`delegate`・`rename-run` も個別承認を推奨する。

| 製品 | 許可するコマンドの指定方法 |
| --- | --- |
| Codex | `prefix_rule(pattern=["agent-skills", "<サブコマンド>"], decision="allow")` |
| Antigravity | `command(agent-skills <サブコマンド>)` |

OpenCode ではローカルの同時実行をメインのモデルと `followup-reviewer` 各 1 体までに抑える。\
組み込みの `explore`・`general` も無効にする場合は、`opencode.jsonc` の `permissions` に次の 2 件を追加する。

```jsonc
{
  "permissions": [
    { "action": "subagent", "resource": "explore", "effect": "deny" },
    { "action": "subagent", "resource": "general", "effect": "deny" }
  ]
}
```

</details>

<details>
<summary>バージョンを戻す</summary>

1. 現在の版で `scripts/link-skills.sh --unlink --all` を実行し、OpenCode を含む全製品の管理リンクを解除する。
2. checkout を目的の版に戻す。\
   専用 CLI の入口が残っている場合は `readlink "${AGENT_SKILLS_BIN_DIR:-$HOME/.local/bin}/agent-skills"` でリンク先を確認する。\
   別の checkout や管理外のファイルの場合は変更せず、ここで止める。
3. 対象の checkout の `scripts/agent-skills` へのリンクが残っていれば、そのリンクを外す。\
   入口を外した場合だけ `~/.config/agent-skills/cli.json`（`XDG_CONFIG_HOME` が絶対パスならその配下の `agent-skills/cli.json`）を削除する。
4. 戻した版の手順で導入し、`check-skills` で確認する。\
   専用 CLI を使う場合は `agent-skills version` も確認する。\
   必要に応じて退避先 `${XDG_STATE_HOME:-$HOME/.local/state}/agent-skills/backup/` からファイルを復元し、`configure-reviews` でレビュー担当を再設定する。

</details>

## スキルの選び方

- **[パッシブスキル](#パッシブスキル)** は、普段の依頼に応じてセッションで選んだモデル（Root）が自動で選ぶ。
- **[アクティブスキル](#アクティブスキル)** は、スキル名を指定したときだけ起動する。

どちらも Claude Code・Antigravity・OpenCode では `/スキル名`、Codex では `$スキル名` で呼び出せる。

| やりたいこと | 使うスキル |
| --- | --- |
| 調査・実装・検証を分担する | [開発系](#開発系)から Root が選択 |
| 設計案を 3 モデルで比較する | [magi-planning](#magi-で設計案を比較する) |
| 挙動を保ったままコード・テスト・文書を整える | [refactor-codebase または個別の工程](#リファクタリング系) |
| 実装後の差分をレビューする | [review-code-changes](#開発系) |
| レビュー担当を確認・変更する | [configure-reviews](#委任とレビューの担当) |
| GitHub のタスクを整理する、次の作業を決める | [補助系](#補助系) |
| 内容に合わせてファイル名を整える | [rename-files](#雑務系) |

## 導入後の開発フロー例

通常は Root が設計し、[MAGI](#magi-で設計案を比較する) を明示指定した場合は 3 モデルが設計案を比較する。\
合議は計画の提示でいったん終了し、ユーザーが実装を依頼すると通常の流れに合流する。

図では、実装後の[レビュー担当](#委任とレビューの担当)に Opus・Astra・Neon の 3 体を選んだ例を示す。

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

## 委任とレビューの担当

| 製品 | 探索・実装・検査の委任先 | レビュー設定がないときの担当 |
| --- | --- | --- |
| Claude Code | Haiku（`max`） | Opus（`opus`） |
| Codex | Luna（`max`） | Astra（`astra`） |
| Antigravity | 探索・検査は `flash`、実装は `pro` | Neon（`neon`） |
| OpenCode | 外部 CLI で探索は Haiku、実装・検査は Luna（いずれも `max`） | Root と同じモデル 1 体（`root`） |

導入・更新時は、設定がない製品だけレビュー担当を自動で選ぶ。

- **Claude Code・Codex・Antigravity** は、表の担当にログイン済みの外部 CLI の担当を加える。
- **OpenCode** は、ログイン済みの外部担当がいれば、その担当だけでレビューする。

更新後も既定の 1 体だけでレビューするには、`configure-reviews` の `save --changes` で表の右端にある担当名（Codex なら `astra`）を一つだけ保存する。\
この設定はレビュー専用で、OpenCode の委任と MAGI では引き続き外部 CLI を使う。

実装を委任した場合は、ユーザーが明示的に省略した場合を除き、統合後の差分をレビューする。\
各担当が同じ差分を独立に確認し、Root が指摘の根拠を確かめて採否を決める。

<details>
<summary>レビュー担当を確認・変更する（configure-reviews）</summary>

`configure-reviews` の設定は製品ごとに保存され、他のリポジトリや新しいチャットでも使われる。

| 目的 | 操作 |
| --- | --- |
| 現在の担当を確認 | `show` |
| ログイン済みの担当を再検出して保存 | `auto` |
| モデルから実際に応答があるか確認 | `probe`（`check-skills` と `auto` は推論を実行しない） |
| 担当を指定して保存 | `save --changes` に `astra`・`opus`・`neon` から 1 体以上を指定 |
| 設定を削除して上表の単体担当に戻す | `reset`（次の導入・更新時に再び自動設定される） |

OpenCode では `root` 単独も選べる。\
[修正箇所の再確認](references/review-followup.md)が必要な場合は、全製品で Root と同じモデル・推論レベルの `followup-reviewer` 1 体が担当する。

</details>

<details>
<summary>レビューの推論レベルと外部 CLI のタイムアウト</summary>

Root の推論レベルに対応する行から、各担当の推論レベルと制限時間を読み取る。\
OpenCode は `T3` 固定で、担当 `root` は親の推論レベルを引き継ぐ。

| 内部ティア | Root（Carbon 以外） | Root（Carbon） | Neon | Opus | Astra | 制限時間 |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `T1` | `low` | — | `low` | `low` | `low` | 5 分 |
| `T2` | `medium` | `low` | `medium` | `medium` | `medium` | 10 分 |
| `T3` | `high` | `medium` | `high` | `high` | `high` | 15 分 |
| `T4` | `xhigh` | — | `xhigh` | `xhigh` | `xhigh` | 20 分 |
| `T5` | `max` | `high` | `xhigh` | `max` | `max` | 30 分 |
| `T6` | `ultra` | — | `xhigh` | `max` | `ultra` | 30 分 |

Gemini 4 では `max`・`ultra` を選べない。\
詳細は[推論レベルの変換処理](scripts/review_providers.py)と[サブエージェントの設定](targets/agent-policies.toml)を参照。

</details>

## MAGI で設計案を比較する

設計の選択に迷ったら、3 モデルに案の比較を依頼できる。\
Codex では `$magi-planning`、他の 3 製品では `/magi-planning` に続けて、課題と共有してよい範囲を伝える。\
合議の提案に「はい」と答えただけでは、資料の共有も合議も始まらない。

| 構成 | 参加モデル |
| --- | --- |
| `standard`（既定） | Astra・Opus・Neon |
| `--profile deep` | Astra・Fable・Carbon |

各工程で 3 モデル全員の完了を待つため、モデルの実行は立案から始めると計 6 回、評決のみなら計 3 回。\
Root が得票と根拠を照合し、**実装計画を提示したところで終了する**。\
実装は別途依頼する。

## パッシブスキル

製品名のリンクから、その製品での手順と実行条件を確認できる。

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

一覧からスキルを選び、[製品ごとの形式](#スキルの選び方)で呼び出す。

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
| magi-planning | [Claude Code](dist/claude-code/skills/magi-planning/SKILL.md)・[Codex](dist/codex/skills/magi-planning/SKILL.md)・[Antigravity](dist/antigravity/skills/magi-planning/SKILL.md)・[OpenCode](dist/opencode/skills/magi-planning/SKILL.md) | 3 モデルが独自に立てた案や指定された候補を批評・投票し、実装計画にまとめる |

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

[dist/](dist/) は配布用の生成物。\
変更内容に応じて次の原稿を編集し、[作成・変更ルール](AGENTS.md)に沿って配布物を再生成する。

| 変更するもの | 編集元 |
| --- | --- |
| 各製品に共通の説明・目的・手順・呼び出し区分 | [skills/](skills/) の各 `definition.md` |
| 一つのスキルで使う処理・資料 | `skills/<名前>/{scripts,references,assets}/` |
| 複数スキルで使う判断基準・処理 | [references/](references/)・[scripts/](scripts/) |
| 製品固有のスキル実行手順 | `targets/<製品>/skills/<名前>/execution.md` |
| 製品固有の引数・表示・許可ツール | `targets/<製品>/skills/<名前>/settings.toml` |
| 製品の配置・サブエージェント | [Claude Code](targets/claude-code/)・[Codex](targets/codex/)・[Antigravity](targets/antigravity/)・[OpenCode](targets/opencode/) |
| サブエージェントのモデル・推論レベル方針 | `targets/agent-policies.toml` |

全体を展開した checkout で Python 3.11 以降を使い、[CI](.github/workflows/check-skills.yml) と同じく警告もエラーとして扱う。

```bash
python3 scripts/build-skills.py --write
python3 scripts/build-skills.py --check --strict
scripts/check-descriptions.sh --strict
python3 -B scripts/run-tests.py
git diff --check
```

確認が通ったら原稿と配布物を一緒にコミットする。\
スキルやサブエージェントを追加・改名・削除したら、`scripts/link-skills.sh --installed` で手元の環境に反映する。\
Codex のサブエージェントはファイルをコピーするため、内容だけを変更した場合も同じコマンドを実行する。

## 関連情報

- [共通の判断基準](references/)
- [セキュリティ監査スキル](https://github.com/nir-nmttg/security-audit-workflow)
- [MIT License](LICENSE)
