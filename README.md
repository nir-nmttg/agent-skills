# agent-skills

Claude Code と Codex 向けの、特定のプロジェクトに依存しない汎用スキル集。\
導入すると、Claude Code に普段どおり頼むだけで、次のように作業が進む。

- 設計を GPT-6.2 Astra と Fable 5.2 が、差分を GPT-6.2 Sol と Opus 5.5（リスクの大きい変更は Astra と Fable）がレビューする。
- コードの検索・実装・文書の編集と、テスト・lint などの確認を、Haiku 5.5 が受け持つ。
- Claude が結果を自然な日本語で報告する。

作業ごとに、次のエージェントのスキルを使う。

| 作業 | Claude Code | Codex |
| --- | --- | --- |
| 開発 | [設計・実装・確認・レビュー・報告](#自動で使われるスキル) | [設計・実装・確認・レビュー・報告](#codex-用スキル一覧) |
| 整備（リファクタリング） | [コード・テスト・文書を整える](#リファクタリング用スキル) | [コード・テスト・文書を整える](#codex-用スキル一覧) |
| [GitHub の確認・Web の調査など](#指定して使うスキル) | Issue / PR の一覧、Web の調査、このスキル集の更新 | — |
| [開発以外](#開発以外のスキル) | — | ファイルを内容から改名する |

Claude は作業の一部を次のサブエージェントや Codex CLI に任せ、指示・採否・反映を受け持つ。

| 任せる先 | 任せること | スキル |
| --- | --- | --- |
| Haiku 5.5 | コードの検索、実装・文書の編集と、テスト・lint・CI ログなどの確認 | haiku-explore・haiku-implementation・haiku-check |
| GPT-6.2 Astra（Codex CLI）と Fable 5.2 | 設計のレビューと、リスクの大きい差分のレビュー | plan-cross-review・implementation-cross-review |
| GPT-6.2 Sol（Codex CLI）と Opus 5.5 | 差分のレビューと、差分が既存の設計に沿っているかの確認 | implementation-cross-review・architecture-alignment-cross-review |

Claude Code は Opus 5.5 の推論レベル high で動かすことを推奨する。

Codex では、探索・実装・確認を GPT-6 Luna（max）に任せる。\
設計と高リスクな差分は Astra と Sol、通常の差分と既存設計への適合は Sol と Terra が、ルートと同じ推論レベルでレビューする。\
Codex が指示・採否・反映を受け持つ。

## はじめに

1. メインの checkout の直下でリンクする。

   ```bash
   scripts/link-skills.sh
   ```

   Claude Code 用は `~/.claude/skills/`・`~/.claude/agents/`、Codex 用は `~/.agents/skills/`・`~/.codex/agents/` にリンクされる。\
   スキルの追加・改名・削除のあとも再実行し、反映されなければ新しいセッションを始めるか Codex を再起動する。\
   導入したあとは、Claude Code から skills-update を呼べば、取り込み・リンク・確認を 1 回で済ませられる。

   <details>
   <summary>リンクの細かい動き</summary>

   - git worktree からは実行できない。
   - `CLAUDE_CONFIG_DIR` があれば、Claude Code 用はその配下にリンクする。
   - `CODEX_HOME` があれば、Codex のサブエージェントはその配下にリンクする。
   - `--claude` / `--codex` で片方だけにできる。
   - 既存の同名ファイルや、別の場所への有効なリンクは上書きしない。
   - git で追跡していないスキル・エージェントは新しくリンクしない（すでにあるリンクは残して知らせる）。

   </details>

2. skills-preflight（[Claude Code](.claude/skills/skills-preflight/SKILL.md)・[Codex](.agents/skills/skills-preflight/SKILL.md)）で、必要なコマンド・ログイン・リンクを確かめる（Claude Code では足りないコマンドとリンクを了承を得てから入れる）。\
   自動で使われるレビューと、Haiku・Luna への実装の委任には、次の前提が要る（細かい条件は各 SKILL.md にある）。

   | 前提 | 使うスキル |
   | --- | --- |
   | `perl` | plan-cross-review・haiku-implementation・architecture-alignment-cross-review・implementation-cross-review・codebase-cleanup-workflow |
   | `jq` | haiku-implementation、クロスレビューの Codex の担当（architecture-alignment-cross-review の Sol を含む） |
   | `codex` のログイン | クロスレビューの Codex の担当、plan-review・architecture-alignment-review・implementation-review |
   | Git と Python 3.9 以降 | luna-implementation・luna-check と Codex のレビュー 3 本 |
   | GPT-6 Luna を選べる Codex のサブエージェント | luna-explore・luna-implementation・luna-check |
   | メインが auto モードと確認できる | haiku-implementation、codebase-cleanup-workflow で実装を Haiku に委任するとき |

   ほかの前提は、次のスキルや場面でだけ要る（自動で使われるスキルの分も含む）。

   <details>
   <summary>スキルや場面ごとの前提</summary>

   | 前提 | 使うスキル |
   | --- | --- |
   | `gh` のログイン | gh-todo、haiku-check・luna-check で CI のログを見るとき |
   | Claude Code・Codex の各デスクトップアプリ | session-status-emoji |
   | 組み込みブラウザか Claude in Chrome | browser-readonly-research |
   | 組み込みブラウザ | ui-behavior-check（ないときは動作確認を未検証にする） |
   | Python 3.9 以降 | rename-files-by-content、Codex の codebase-cleanup-workflow |
   | macOS または Linux（WSL を含む） | luna-implementation の worktree 補助スクリプト、Codex の codebase-cleanup-workflow |
   | 対象が git リポジトリで、未コミットの変更がない | codebase-cleanup-workflow |

   </details>

## Claude Code 用スキル一覧

`/スキル名` で指定して使う。\
自動で使われるスキルも、指定や話しかけで使える。

### 自動で使われるスキル

条件に当たると、頼まれなくても使う。\
作業の流れのどこで使うかは次のとおり。

```mermaid
flowchart LR
  subgraph start[セッション開始]
    S[session-status-emoji]
  end
  subgraph design[設計]
    E[haiku-explore] --> P[plan-cross-review]
  end
  subgraph impl[実装]
    I[haiku-implementation]
  end
  subgraph check[確認]
    T[haiku-check] --> A[architecture-alignment-cross-review] --> U[ui-behavior-check]
  end
  subgraph review[レビュー]
    R[implementation-cross-review]
  end
  subgraph report[報告]
    J[japanese-report]
  end
  S --> E
  P --> I --> T
  U --> R --> J
```

| スキル | できること | 使う場面 |
| --- | --- | --- |
| [session-status-emoji](.claude/skills/session-status-emoji/SKILL.md) | セッション名に作業の段階の絵文字を付ける | デスクトップアプリの全セッション |
| [haiku-explore](.claude/skills/haiku-explore/SKILL.md) | コードの広い検索を Haiku 5.5 に任せ、結論と場所だけを受け取る | 場所の見当がつかない検索 |
| [plan-cross-review](.claude/skills/plan-cross-review/SKILL.md) | 設計を Astra と Fable にレビューさせる | 設計・実装計画を示す前 |
| [haiku-implementation](.claude/skills/haiku-implementation/SKILL.md) | 実装と文書の編集を Haiku 5.5 に任せ、手分けして進める | 指示書に書けて確かめられる実装・文書の編集 |
| [haiku-check](.claude/skills/haiku-check/SKILL.md) | テスト・lint・CI ログの確認を Haiku 5.5 に任せる | 長い出力の確認や失敗の切り分け |
| [architecture-alignment-cross-review](.claude/skills/architecture-alignment-cross-review/SKILL.md) | 差分が既存の設計に沿っているかを Sol と Opus に確かめさせて直す | 構造を選ぶ実装のテストの後 |
| [ui-behavior-check](.claude/skills/ui-behavior-check/SKILL.md) | 開発サーバーを起動し、画面を操作して動作を確かめる | Web の画面に出る変更の後 |
| [implementation-cross-review](.claude/skills/implementation-cross-review/SKILL.md) | 差分を Sol と Opus（リスクの大きい変更は Astra と Fable）にレビューさせて直す | 完了報告・コミット・PR の前 |
| [japanese-report](.claude/skills/japanese-report/SKILL.md) | 前提・変更前後・確認結果を文章・表・図で伝える | 報告・進捗・質問、英語の指示のあと |

### リファクタリング用スキル

指定したときだけ使い、振る舞いを変えずにコード・テスト・文書を整える。

| 工程 | スキル | できること |
| --- | --- | --- |
| 1〜6 | [codebase-cleanup-workflow](.claude/skills/codebase-cleanup-workflow/SKILL.md) | 下の 6 本を順に使い、工程ごとに Haiku の確認とクロスレビューを挟んで作業ブランチにコミットする |
| 1 | [architecture-alignment-refactor](.claude/skills/architecture-alignment-refactor/SKILL.md) | 設計方針から外れた責務分担や依存関係を直す |
| 2 | [overengineering-refactor](.claude/skills/overengineering-refactor/SKILL.md) | 過剰な抽象化・汎用化・防御的実装や未使用コードを取り除く |
| 3 | [code-structure-refactor](.claude/skills/code-structure-refactor/SKILL.md) | 責務の混在や重複を、分割・共通化で直す |
| 4 | [test-suite-refactor](.claude/skills/test-suite-refactor/SKILL.md) | 検出力を保ったまま、テストの重複を整理する |
| 5 | [code-order-refactor](.claude/skills/code-order-refactor/SKILL.md) | メソッドや関数を読みやすい順に並べ替える |
| 6 | [docs-align-with-code](.claude/skills/docs-align-with-code/SKILL.md) | 実装に合わせて文書を更新する |

### 指定して使うスキル

次の作業の提案、GitHub の Issue / PR の一覧、Web での調査、このスキル集の更新など、必要なときに呼ぶ。

| スキル | できること |
| --- | --- |
| [whats-next](.claude/skills/whats-next/SKILL.md) | 進捗と次のアクションを 1 つ示し、承認後に進める |
| [gh-todo](.claude/skills/gh-todo/SKILL.md) | レビュー依頼・メンション・自分の Issue / PR を一覧にする |
| [browser-readonly-research](.claude/skills/browser-readonly-research/SKILL.md) | Web ページを読むだけで調べてまとめる |
| [skills-update](.claude/skills/skills-update/SKILL.md) | このスキル集を最新に取り込み、Claude Code・Codex へリンクし直して、使えるスキルを確かめる |

## Codex 用スキル一覧

「使う場面」の条件に当てはまるスキルは、依頼がなくても自動で使う。\
使う場面が「—」のスキルは、`$スキル名` で指定して使う。

| スキル | できること | 使う場面 |
| --- | --- | --- |
| [session-status-emoji](.agents/skills/session-status-emoji/SKILL.md) | チャット名に作業段階の絵文字を付ける | デスクトップアプリでの開始・段階変更・終了時 |
| [luna-explore](.agents/skills/luna-explore/SKILL.md) | 広い検索を Luna に任せ、結論と根拠の場所を受け取る | 場所の見当がつかないコードの調査 |
| [plan-review](.agents/skills/plan-review/SKILL.md) | 設計案を Astra と Sol にレビューさせる | 設計や実装計画の提示・実装前 |
| [luna-implementation](.agents/skills/luna-implementation/SKILL.md) | 実装・文書の編集を Luna に任せ、確認した差分を反映する | 要件と確認方法が明確な編集 |
| [luna-check](.agents/skills/luna-check/SKILL.md) | テスト・lint・CI ログの確認を Luna に任せる | 長い出力の確認・失敗の切り分け |
| [architecture-alignment-review](.agents/skills/architecture-alignment-review/SKILL.md) | 既存設計に沿う変更か Sol と Terra に確認させる | 構造上の判断を含む変更のテスト後 |
| [ui-behavior-check](.agents/skills/ui-behavior-check/SKILL.md) | 開発環境の画面を操作して表示と挙動を確かめる | Web の画面に出る変更の後 |
| [implementation-review](.agents/skills/implementation-review/SKILL.md) | 差分を Sol と Terra、高リスクな変更は Astra と Sol にレビューさせる | 動作や説明の意味が変わる変更の完了前 |
| [japanese-report](.agents/skills/japanese-report/SKILL.md) | 前提・変更前後・確認結果を文章・表・図で伝える | 報告・進捗・質問、英語の指示のあと |
| [codebase-cleanup-workflow](.agents/skills/codebase-cleanup-workflow/SKILL.md) | 6 種類のリファクタリングを順に適用し、検証とコミットを工程ごとに記録する | — |
| [architecture-alignment-refactor](.agents/skills/architecture-alignment-refactor/SKILL.md) | 既存の設計方針から外れた責務や依存関係を直す | — |
| [overengineering-refactor](.agents/skills/overengineering-refactor/SKILL.md) | 契約を保ちながら過剰な抽象化や未使用コードを取り除く | — |
| [code-structure-refactor](.agents/skills/code-structure-refactor/SKILL.md) | 分割と共通化で責務の混在や重複を整理する | — |
| [test-suite-refactor](.agents/skills/test-suite-refactor/SKILL.md) | 同じ不具合を検出できるようテストの重複を整理する | — |
| [code-order-refactor](.agents/skills/code-order-refactor/SKILL.md) | 順序に依存する挙動を保って宣言を並べ替える | — |
| [docs-align-with-code](.agents/skills/docs-align-with-code/SKILL.md) | 利用・開発・運用文書を現在の実装に合わせる | — |

## 開発以外のスキル

Codex 用は `$スキル名` で指定したときだけ使う。

| スキル | エージェント | できること |
| --- | --- | --- |
| [rename-files-by-content](.agents/skills/rename-files-by-content/SKILL.md) | Codex | ファイルを内容から `YYYY-MM-DD_名前` に改名する |

## 関連リポジトリ

| リポジトリ | 内容 |
| --- | --- |
| [security-audit-workflow](https://github.com/nir-nmttg/security-audit-workflow) | Cloudflare の security-audit で監査し、結果を GitHub の Issue にまとめて調べ直す、Claude Code・Codex 向けのスキル集 |
| [README.md を長期記憶にする AGENTS.md](https://gist.github.com/nir-nmttg/84d8e13fa9904cbfe56d05b1a7e90970) | 各ディレクトリの README.md を、設計判断・注意点・責務境界を蓄える長期記憶として、AI に作業前に読ませ、作業後に更新させる AGENTS.md の例 |

## スキルの追加・変更

作り方と変更時の確認は [AGENTS.md](AGENTS.md) にある。\
スキルの作業用ファイルは、このリポジトリの `artifacts/<スキル名>/`（gitignore 済み）に置く。

## ライセンス

[MIT License](LICENSE)
