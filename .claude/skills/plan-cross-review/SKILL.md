---
name: plan-cross-review
description: Claude が考えた設計（会話中の案や設計書）を Codex CLI の GPT-6.2 Astra と Fable 5.2 に同じ依頼でレビューさせる。「この設計を Codex にレビューしてもらって」「Fable で設計をレビューして」などの依頼で使う。依頼がなくても、作り方の判断を含む設計や実装計画は、提示や実装の前に使い、迷ったら使う（除外は本文）。
argument-hint: "[--only astra|sol|fable|opus] [--cd <dir>] [設計書のパス] [補足]"
allowed-tools: Bash(bash *plan-cross-review/scripts/new-run.sh*), Bash(bash *plan-cross-review/scripts/prepare.sh*), Bash(bash *plan-cross-review/scripts/review.sh*), mcp__ccd_session_mgmt__get_usage, Read, Grep, Glob, Write(//**/artifacts/plan-cross-review/**), Edit(//**/artifacts/plan-cross-review/**)
---

# Astra と Fable による設計レビュー

引数: $ARGUMENTS
Claude の推論レベル: ${CLAUDE_EFFORT}

設計・実装計画の明示レビューを頼まれたとき、または作り方に判断が要る案を提示・実装する前に使う。方針が一通りの変更や、ユーザーがレビュー不要とした場合は省く。

## レビュアーの決め方

- 既定は Astra と Fable。自動で使う場合、同じ設計の結果が既にある側は省く。明示的なレビュー依頼では再実行する。
- 「Sol で」「Opus で」は同じ側を置き換える。`--only astra|sol|fable|opus`、「〇〇だけ」は指定の担当だけ。「Codex だけ」は Astra。無効な `--only` は知らせて止める。
- 失敗した場合は `${CLAUDE_SKILL_DIR}/references/reviewers.md` の代替を使う。全員失敗しても未レビューと記録して案を提示できる。

## 対象を用意する

指定された設計書か、会話中の直近の案を使う。案がなければ対象を確認する。実行フォルダを作る。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/new-run.sh" <slug>
```

出力された `requirements.md` にユーザーの要件（R1、R2…）と制約を、`design.md` に設計・根拠・検討案・未確認の前提を書く。外部仕様や移行が関わる場合は、確認済みの出典と復旧方法も添える。設計の不安や他の指摘は渡さない。書いたら依頼を用意する。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/prepare.sh" [--cd <dir>] <実行フォルダ>
```

## レビューを実行する

`${CLAUDE_SKILL_DIR}/../implementation-cross-review/references/workflow.md` の共通手順を使う。Codex の担当がある場合だけ、選んだモデルを渡す。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/review.sh" --model <gpt-6.2-astra|gpt-6.2-sol> --effort "${CLAUDE_EFFORT}" <実行フォルダ>
```

## 判断する

要件ごとの判定が食い違えば、該当する R 番号を設計とコードで確かめる。重要度と採否はスキルの実体を基準に `${CLAUDE_SKILL_DIR}/../../../references/review-judgment.md` を読む。提示前の自分の案なら採用した指摘を反映して提示する。レビューだけの依頼では原文を保ち、変更案を返す。

## 再レビュー

要否・範囲・上限はスキルの実体を基準に `${CLAUDE_SKILL_DIR}/../../../references/review-followup.md` を読む。再レビューするときは `${CLAUDE_SKILL_DIR}/references/followup.md` に従う。確認の担当は Astra 1 体（指定があればその担当）。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/new-run.sh" --followup <直前の実行フォルダ> <slug>-r<回>
```
