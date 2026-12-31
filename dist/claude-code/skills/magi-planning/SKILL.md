---
name: magi-planning
description: "3モデルが独立に立案し、相互批評・投票を経て最小限の実装計画にまとめる。指定された複数案や完了済みの立案結果は直接評決できる。"
disable-model-invocation: true
argument-hint: "[--profile standard|deep] [--absent codex|claude|agy|none] [--substitute <unit>] [--from-run <dir>] [--cd <dir>] [--scope <dir> ...] [--reference <path> ...] [課題または比較する候補案]"
allowed-tools: "Read, Grep, Glob"
---

# 3 モデルの立案と評決で実装計画をまとめる（MAGI Planning）

同じ課題を 3 つの視点（`MELCHIOR-1`・`BALTHASAR-2`・`CASPER-3`）から検討する。通常は独立立案と評決の 2 ラウンドを続けて行い、評決後に一度だけ最終計画を提示する。

## 依頼に応じた進め方

| 入力 | 実行する工程 | 評決の対象 |
| --- | --- | --- |
| 課題、単一の提案、参考案 | 独立立案 → 立案結果の評決 | 3 モデルが独立に作った 3 案。参考案は必要に応じて立案用の `candidates.md` に添える |
| 比較対象として指定された具体的な 2 案以上 | 指定案の評決のみ | 指定された案を `candidates.md` にまとめる |
| `--from-run <立案の実行フォルダ>` | 立案結果の評決のみ | 同じ製品で 3/3 完了した立案の元の 3 案 |

比較対象か参考案かが不明なら、どの案を評決するか先に確認する。`--from-run` と `--candidates-file` は併用できないため、両方の指定があればどちらを使うか確認する。

## 課題と共有範囲

新規の課題や候補案は対象 checkout 外の一時ファイル（`/tmp/<slug>-problem.md`・`/tmp/<slug>-candidates.md` など）に用意する。標準入力 `-` はどちらか一方に使える。

独立立案と指定案の評決では、Root が依頼原文を引用し、目的・提案された手段・確定制約・未確認事項を分けた中立な `problem.md` を作る。確定制約は承認済み事項、明示された必須指定、既存契約に限る。引き継ぎ時は元の課題を使う。ユーザーの追加決定を反映する場合だけ、元の課題に決定した事実を追記した全文を `--problem-file` に渡す。

各担当に同じ資料を渡す。利用提案から引き継いだ共有範囲を守る。範囲が不明なら準備前にユーザーに確認する。

- **独立立案**　全体を共有できる Git リポジトリでは `--scope .` が標準。`--cd` がサブディレクトリでもリポジトリ全体を指す。範囲を絞る場合はルート相対のディレクトリを指定し、複数なら `--scope` を繰り返す。
  - 追跡済みの UTF-8 通常ファイルの作業ツリー版（未コミット変更を含む）を対象とし、機密名・リンク・バイナリ・単体 5 MB 超などは除外する。合計 5,000 件・50 MB のいずれかを超えたら範囲を絞る。必要な未追跡ファイルや範囲外の規約・仕様書は共有可能なものだけ `--reference` で追加する。
  - Git 管理外のコードでは `--scope .` と `--reference` を併用し、明示資料だけを渡す。Git 管理下で個別ファイルに限る場合やコードを扱わない場合は `--scope` を省き、必要な資料を `--reference` で指定する。
- **評決**　`--scope` は立案専用。指定案の評決では根拠資料を `--reference` で渡す。`--from-run` で範囲指定済みの立案を引き継ぐときは、固定資料を再利用し、新規資料だけを `--reference` で追加する。立案で `--scope` を省いた場合は参照先と指示書を読み直すため、評決の `exec --prepare-only` で内容と共有範囲を再確認する。
- ファイル名だけでは共有可否を判断できない。個別ファイルに限る場合や共有可否が不明な場合は、各工程で `exec --prepare-only` を使い、`materials/codebase-index.txt`（範囲指定時）、追加資料、自動同梱の指示書も含めて確認する。共有可否が不明な場合は担当の起動前にユーザーに確認する。

## 各ラウンドの実行

既定の `standard` は Astra・Neon・Opus、`--profile deep` は Astra・Carbon・Fable を使う。1 社欠席時は `--absent <codex|claude|agy>` と `--substitute <代理ユニット>` を指定する。代理は欠席者の視点を引き継ぐ。候補は残り 2 社のうち、選択中のプロファイルと重複しないモデル（OpenAI は `sol`、Google は `neon` / `carbon`、Anthropic は `opus` / `fable`）に限る。代理が未確定なら有効な 2 候補を示し、選んだ会社の利用枠を各ラウンドで 2 体分消費することを伝えてユーザーに選んでもらう。

各ラウンドで 3 者の認証とモデルを事前確認し、共通資料と各担当のプロンプトを固定して 3 者を並列起動する。各実行フォルダの `status.json` で 3 者全員の `completed` を確認する。

独立立案から始めた場合は、立案の 3/3 完了後に共有範囲と構成を確認し、追加の評決指示を待たずに立案フォルダを `--from-run` へ渡す。評決は別の実行フォルダで 1 回だけ行う。

- `--from-run` では `--profile`・`--absent`・`--substitute` を省略して構成を継承する。明示的な変更時は `--profile` で切り替え、`--absent none` で通常の 3 社構成に戻せる。代理が重複した場合は再選択する。
- `--from-run` では、元の 3 回答を匿名の候補案 A・B・C として引き継ぐ。自動生成された `candidates.md` は編集せず、提案元や `run.json` の `candidate_map` を評決担当に渡さない。

失敗時は理由と完了した工程を伝えて停止し、再試行の方法をユーザーに確認する。1 社欠席なら代理を選んで同じ入力・プロファイルで新規実行できる。2 社以上が使えない場合は回復を待つ。

- **入力固定後の失敗**　入力・構成が変わらなければ同じ実行フォルダで未完了の担当だけを再試行する。
- **入力固定前の失敗・入力や構成の変更**　対象の工程を新規実行する。`--from-run` で評決だけをやり直す場合は、完了済みの立案フォルダを再利用し、今回の追加決定や追加資料も再指定する。

## 評決と最終計画

評決の 3/3 完了後に Root が各 `<unit>/answer.md` を集計する。引き継ぎ時は `candidate_map` で提案元を復元し、構成変更時は `from_profile` と `profile` を区別する。各案の根拠を固定資料・実コード・仕様と照合し、確認した事実と推測・未確認事項、得票結果と根拠に基づく推奨を分ける。調査範囲の不足や資料固定後の変更が判断に影響する場合は、その影響を明記する。

- 目的と確定制約を満たす最小構成を選ぶ。公開契約・互換性・権限と安全の境界・データ保護・障害復旧は、実コードや契約で不要と示せる場合を除き維持する。依頼と異なる手段を推す場合、指定手段が必須か不明ならそれに沿う最小案も併記する。
- 推奨案が 1:1:1 に分かれた場合、過半数が `REJECT` の場合、`CONDITIONAL` の必須条件が両立しない場合は、無理に採択せず論点を示す。コードで確かめられない目的・事業判断・選好はユーザーに委ねる。

冒頭で結論と確認事項の有無を示し、代理出席時は「2 社・3 モデル構成（欠席社と代理モデル）」も明記する。以下を一度に報告し、末尾に実行した各ラウンドのフォルダを添えて**このターンで停止する（コード変更には進まない）**。

- **評決集計**　ユニット別の `APPROVE` / `CONDITIONAL` / `REJECT`、推奨案と得票数、引き継ぎ時の提案元。
- **各案への批評と採用条件**　強み・致命的欠陥・必要な修正。全案否決なら変更自体が不要か、全候補に欠陥があるかを区別する。
- **マイノリティレポート**　少数意見・反対票・条件付き指摘の採否と根拠。安全・データ損失・復旧に関わる指摘は不採用でも残す。
- **最終実装計画と確認事項**　最小の実装手順・検証計画、外した過剰要素と理由、未解決事項。変更不要なら根拠と既存の利用手順。

## Claude Code での実行

Anthropic 系ユニット（`opus`=`opus-reviewer`［`claude-opus-5-6`］、`fable`=`fable-planner`［`claude-fable-5-2`］）はサブエージェント、他社ユニット（`astra`・`sol`=Codex CLI、`neon`・`carbon`=`agy` CLI）は外部 CLI で実行する。

選んだ工程に対応するコマンドを使う。独立立案の `--scope .` は共有範囲に合わせて変更・省略する。

```bash
# 独立立案
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" exec --product claude-code planning <slug> [--profile <プロファイル>] [--absent <欠席社>] [--substitute <代理ユニット>] --problem-file <課題ファイル> [--candidates-file <候補ファイル>] [--cd <dir>] --scope . [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}" --prepare-only

# 立案結果の評決（完了した立案フォルダを指定）
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" exec --product claude-code vote <slug> --from-run <立案の実行フォルダ> [--problem-file <追加決定を反映した課題ファイル>] [--profile <プロファイル>] [--absent <欠席社またはnone>] [--substitute <代理ユニット>] [--cd <dir>] [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}" --prepare-only

# 指定案の評決（比較する複数案を指定）
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" exec --product claude-code vote <slug> [--profile <プロファイル>] [--absent <欠席社>] [--substitute <代理ユニット>] --problem-file <課題ファイル> --candidates-file <候補ファイル> [--cd <dir>] [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}" --prepare-only
```

各ラウンドの `exec --prepare-only` で入力を固定し、出力の `provider`・`effective_effort`・プロンプトパスを確認する。そのラウンドのネイティブ担当（`provider=agent`）と外部 CLI 担当を同じターンで並列起動する。
- ネイティブ担当（`opus`→`opus-reviewer`、`fable`→`fable-planner`）: 該当する各ユニットについて Agent ツールの `subagent_type` に対応するサブエージェントを指定し、`model` 引数は省略し、`effort` にはそのユニットの `effective_effort` を指定する。入力には `<実行フォルダ>/prompt-<unit>.md` の絶対パスを渡す。完了後に各ユニットを `record` で記録する（`record` の `--effort` には Root の `${CLAUDE_EFFORT}` を渡す）。
- 外部 CLI 担当: 同じラウンドの実行フォルダで下の `run` を実行する。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" run <実行フォルダ> [--only <ユニット>] --effort "${CLAUDE_EFFORT}" [--timeout <秒>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" record <実行フォルダ> <ネイティブ担当> --answer-file - --effort "${CLAUDE_EFFORT}"
```

ネイティブ担当の失敗は `record <実行フォルダ> <ネイティブ担当> --failed --reason "<理由>" --effort "${CLAUDE_EFFORT}"` で記録する。
