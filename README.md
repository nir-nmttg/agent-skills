# agent-skills

Claude Code・Codex・Antigravity・OpenCode で、複数のエージェントが調査・実装・検証を分担するためのスキル集です。

> 検索条件を変えたら 1 ページ目に戻るようにして、再発を防ぐテストも追加してほしい。

いつもどおりに依頼すると、チャットで選んだモデル（Root）が必要に応じて調査や修正、テストをサブエージェントに任せます。\
この例なら、2 ページ目で検索条件を変えて 1 ページ目に戻るか、ブラウザでも確認できます。

- **実装前**に設計で迷ったら、[MAGI](#magi-で設計案を比較する) で 3 モデルの意見が分かれた点や、各案の採用条件を比べられます。
- **実装後**は、レビュー担当を複数選んでおくと、各モデルが同じ差分を独立に読み、見落としを補い合えます。

[導入と更新](#導入と更新) · [レビュー担当](#委任とレビューの担当) · [開発フロー図](#導入後の開発フロー例) · [自動で選ばれるスキル](#パッシブスキル) · [指定して使うスキル](#アクティブスキル)

## 導入と更新

Git と Python 3.9 以降を用意します。\
導入後もこのフォルダを参照するため、継続して使える場所にクローンしてください。

```bash
git clone https://github.com/nir-nmttg/agent-skills.git
cd agent-skills
```

使う製品のコマンドをターミナルで実行し、**新しいチャット**で `check-skills` を呼びます。\
利用できるスキルと、不足しているコマンドや認証を確認できます。

| 製品 | ターミナルで導入 | チャットで確認 | チャットで更新 |
| --- | --- | --- | --- |
| Claude Code | `scripts/link-skills.sh --claude` | `/check-skills` | `/update-skills` |
| Codex | `scripts/link-skills.sh --codex` | `$check-skills` | `$update-skills` |
| Antigravity | `scripts/link-skills.sh --antigravity` | `/check-skills` | `/update-skills` |
| OpenCode | `scripts/link-skills.sh --opencode` | `/check-skills` | `/update-skills` |

> [!IMPORTANT]
> **作業を始める前に、[レビュー担当](#委任とレビューの担当)を確認してください。**\
> 導入時にログイン済みの外部 CLI が自動で選ばれることがあります。\
> 外部 CLI を使うレビューや MAGI では、対象のコードや差分が外部サービスに送信されます。\
> OpenCode でローカルモデルを使う場合も、共有範囲を確認し、秘密情報を除いてください。

- **複数製品**は `--claude --codex` のように併記でき、全製品には `--all` を使えます。
- **更新**は作業後にいずれかの製品で `update-skills` を一度呼ぶと、導入済みの全製品に反映されます。
- **解除**はクローン先で `scripts/link-skills.sh --unlink --codex` のように製品を指定します。\
  すべて解除する場合は `scripts/link-skills.sh --unlink --all` を使います。

[スキルが表示されないとき・配置先・実行許可・復旧手順](docs/setup.md)

<details>
<summary>使う機能ごとの前提を確認する</summary>

### 自動のレビュー・委任で使う前提

| 製品 | 必要な環境 |
| --- | --- |
| Claude Code | Opus と Haiku が使える Claude Code、実装委任には `perl` と Python 3 |
| Codex | Astra と Luna を指定できるサブエージェント |
| Antigravity | Neon レビューには Google AI Ultra の個人アカウントでログインした [`agy`](https://antigravity.google/docs/getting-started) |
| OpenCode | `opencode` |

### スキル固有の前提

| 機能 | 必要な環境 |
| --- | --- |
| 外部担当を加えたレビュー | 担当の CLI にログイン済み（Astra は `codex`、Opus は `claude`、Neon は `agy`） |
| `magi-planning` | [選んだ構成](#magi-で設計案を比較する)の 3 モデル。Claude Code・Codex の自社モデルはサブエージェント、他は各社の CLI を使用 |
| 実装の並行委任（Claude Code・Codex・Antigravity） | macOS または Linux（WSL を含む）と Git worktree |
| `verify-ui-in-browser` | 操作できるブラウザ（Antigravity CLI は Chrome、OpenCode はブラウザ操作 MCP など） |
| GitHub のタスク・PR・CI ログの確認 | ログイン済みの `gh` |
| sparse checkout での単独更新 | `git sparse-checkout check-rules` |

</details>

## スキルの選び方

普段はやりたいことを伝えると、Root が必要な[パッシブスキル](#パッシブスキル)を選びます。\
設計案の比較や[リファクタリング](#リファクタリング系)などの[アクティブスキル](#アクティブスキル)は、名前を指定したときだけ動きます。\
どちらも **Codex は `$スキル名`、Claude Code・Antigravity・OpenCode は `/スキル名`** で呼び出せます。

## 委任とレビューの担当

チャットで `$configure-reviews show`（Codex 以外は `/configure-reviews show`）を使うと、現在のレビュー担当を確認できます。\
導入・更新時に設定がなければ、下表のレビュー担当にログイン済みの外部担当を加えて保存します。\
OpenCode は外部担当がいれば、その担当だけを使います。

| 製品 | 調査・実装・検証の委任先 | 設定がないときのレビュー担当 |
| --- | --- | --- |
| Claude Code | Haiku | Opus（`opus`） |
| Codex | Luna | Astra（`astra`） |
| Antigravity | 調査・検証は `flash`、実装は `pro` | Neon（`neon`） |
| OpenCode | Root と同じモデル（実装の委任は単発の直接編集のみ） | Root と同じモデル（`root`） |

`configure-reviews` の設定は同じ製品の全プロジェクトに適用され、MAGI の参加モデルには影響しません。

- **担当を 1 体に固定する**には、`save --changes` に表の右端の担当名を指定します。\
  Codex なら `$configure-reviews save --changes astra`、OpenCode なら `/configure-reviews save --changes root` です。
- **後からログインした担当を加える**には、`auto` で再検出して保存します。
- **設定を削除する**には `reset` を使います。\
  次の導入・更新時に外部担当が再び選ばれることがあります。

実装を委任した場合は、省略を依頼しない限り、統合後の差分をレビューします。\
Root が各担当の指摘を確かめ、どの修正を採用するか判断します。

## MAGI で設計案を比較する

MAGI では、**3 つの AI が同じ課題に対して別々に設計案を出し、互いの案を比較します**。\
すでに候補があるときは、その比較だけを頼めます。

**依頼の例**（Codex 以外では先頭を `/magi-planning` に変更）

> `$magi-planning` 記事の下書きをブラウザに保存する案と、サーバーに保存する案を比較して。\
> コードは共有せず、外部の AI に渡す資料は送信前に見せて。

3 つの AI が各案の利点と弱点を検討し、どの案を推すか投票します。\
チャットで選んだ AI が、投票結果や少数意見を踏まえ、**どんな条件ならどの案が向いているか**をまとめます。

**回答の例（抜粋）**

> スマホで書き始めた記事の続きをパソコンで書くなら、サーバー保存がおすすめです。\
> 同じブラウザで下書きを開き直せれば十分なら、ブラウザ保存のほうが実装は簡単です。

**MAGI は結果を報告したところで止まり、コードは変更しません。**\
「次の選択」に番号で返信すると、実装など、その選択肢に書かれた作業が始まります。

<details>
<summary>起動方法・参加モデル・実行回数</summary>

MAGI の利用を提案されても、「はい」と答えただけでは資料の共有も比較も始まりません。\
スキル名に続けて、決めたいことと外部に共有してよい範囲を伝えてください。

- **課題から相談する場合**は、3 つの AI が別々に案を作り、誰がどの案を出したかを伏せて比較・投票します（3 モデル × 2 回）。
- **比較したい案を 2 つ以上指定した場合**は、その案の比較・投票だけを行います（3 モデル × 1 回）。

参加モデルは既定で Astra・Opus・Neon、`--profile deep` では Astra・Fable・Carbon です。\
各工程で 3 モデル全員の回答が必要です。

</details>

## 導入後の開発フロー例

通常は Root が設計し、MAGI を指定した場合は計画を確認してから実装を依頼します。\
図は実装後に Opus・Astra・Neon の 3 体でレビューする例です。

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

## パッシブスキル

製品名を選ぶと、その製品での手順と実行条件を確認できます。

### 開発系

| スキル | エージェント | できること | 使う場面 |
| --- | --- | --- | --- |
| delegate-codebase-exploration | [Claude Code](dist/claude-code/skills/delegate-codebase-exploration/SKILL.md)・[Codex](dist/codex/skills/delegate-codebase-exploration/SKILL.md)・[Antigravity](dist/antigravity/skills/delegate-codebase-exploration/SKILL.md)・[OpenCode](dist/opencode/skills/delegate-codebase-exploration/SKILL.md) | 定義や呼び出し元、類似の実装を探す | 影響範囲が広いとき |
| suggest-magi-planning | [Claude Code](dist/claude-code/skills/suggest-magi-planning/SKILL.md)・[Codex](dist/codex/skills/suggest-magi-planning/SKILL.md)・[Antigravity](dist/antigravity/skills/suggest-magi-planning/SKILL.md)・[OpenCode](dist/opencode/skills/suggest-magi-planning/SKILL.md) | MAGI を使う理由と呼び出し方を案内する | 後戻りが難しく、案を絞れないとき |
| delegate-implementation | [Claude Code](dist/claude-code/skills/delegate-implementation/SKILL.md)・[Codex](dist/codex/skills/delegate-implementation/SKILL.md)・[Antigravity](dist/antigravity/skills/delegate-implementation/SKILL.md)・[OpenCode](dist/opencode/skills/delegate-implementation/SKILL.md) | コードや文書の編集を実装担当に任せる | 要件・範囲・確認方法が決まったまとまった編集 |
| delegate-automated-checks | [Claude Code](dist/claude-code/skills/delegate-automated-checks/SKILL.md)・[Codex](dist/codex/skills/delegate-automated-checks/SKILL.md)・[Antigravity](dist/antigravity/skills/delegate-automated-checks/SKILL.md)・[OpenCode](dist/opencode/skills/delegate-automated-checks/SKILL.md) | テスト・lint・ビルド・CI 出力の確認を任せる | テスト全体・複数検査・長い失敗ログの確認 |
| verify-ui-in-browser | [Claude Code](dist/claude-code/skills/verify-ui-in-browser/SKILL.md)・[Codex](dist/codex/skills/verify-ui-in-browser/SKILL.md)・[Antigravity](dist/antigravity/skills/verify-ui-in-browser/SKILL.md)・[OpenCode](dist/opencode/skills/verify-ui-in-browser/SKILL.md) | ブラウザで画面の表示や操作を確かめる | Web アプリの表示・遷移・入力が変わるとき |
| review-code-changes | [Claude Code](dist/claude-code/skills/review-code-changes/SKILL.md)・[Codex](dist/codex/skills/review-code-changes/SKILL.md)・[Antigravity](dist/antigravity/skills/review-code-changes/SKILL.md)・[OpenCode](dist/opencode/skills/review-code-changes/SKILL.md) | 各担当が差分を独立に読み、不具合や設計とのずれを探す | 挙動・説明の意味・構造が変わるとき |

## アクティブスキル

[製品ごとの形式](#スキルの選び方)でスキル名を指定します。

### リファクタリング系

挙動を保ちながら、6 工程をまとめて実行することも、必要な工程だけ選ぶこともできます。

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
| magi-planning | [Claude Code](dist/claude-code/skills/magi-planning/SKILL.md)・[Codex](dist/codex/skills/magi-planning/SKILL.md)・[Antigravity](dist/antigravity/skills/magi-planning/SKILL.md)・[OpenCode](dist/opencode/skills/magi-planning/SKILL.md) | 3 モデルで設計案を比較し、実装計画や残る論点を示す |

### 導入系

| スキル | エージェント | できること |
| --- | --- | --- |
| check-skills | [Claude Code](dist/claude-code/skills/check-skills/SKILL.md)・[Codex](dist/codex/skills/check-skills/SKILL.md)・[Antigravity](dist/antigravity/skills/check-skills/SKILL.md)・[OpenCode](dist/opencode/skills/check-skills/SKILL.md) | コマンド・認証・リンクなど、スキルを使う前提を確認する |
| update-skills | [Claude Code](dist/claude-code/skills/update-skills/SKILL.md)・[Codex](dist/codex/skills/update-skills/SKILL.md)・[Antigravity](dist/antigravity/skills/update-skills/SKILL.md)・[OpenCode](dist/opencode/skills/update-skills/SKILL.md) | スキル集を更新し、導入済み全環境のリンクを整えて導入状態を確認する |

### 設定系

| スキル | エージェント | できること |
| --- | --- | --- |
| configure-reviews | [Claude Code](dist/claude-code/skills/configure-reviews/SKILL.md)・[Codex](dist/codex/skills/configure-reviews/SKILL.md)・[Antigravity](dist/antigravity/skills/configure-reviews/SKILL.md)・[OpenCode](dist/opencode/skills/configure-reviews/SKILL.md) | レビュー担当の確認・変更やモデルの応答確認を行う |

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

---

[スキルの作成・変更手順](AGENTS.md) · [セキュリティ監査スキル](https://github.com/nir-nmttg/security-audit-orchestrator) · [README.md で AI の記憶を引き継ぐ仕組み](https://gist.github.com/nir-nmttg/84d8e13fa9904cbfe56d05b1a7e90970) · [MIT License](LICENSE)
