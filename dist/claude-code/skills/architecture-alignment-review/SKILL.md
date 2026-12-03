---
name: architecture-alignment-review
description: "配置・責務・依存の向きが既存の設計に沿うか、Sol と Opus が独立して確認する。構造上の判断を含む変更のテスト後に使う。"
argument-hint: "[--base <ref> | --commit <sha> | --uncommitted] [補足]"
allowed-tools: "Bash(bash *architecture-alignment-review/scripts/new-run.sh*), Bash(bash *architecture-alignment-review/scripts/prepare.sh*), Bash(bash *architecture-alignment-review/scripts/review.sh*), Read, Grep, Glob, Write(//**/artifacts/architecture-alignment-review/claude/**), Edit(//**/artifacts/architecture-alignment-review/claude/**), Write(//**/artifacts/architecture-alignment-cross-review/**), Edit(//**/artifacts/architecture-alignment-cross-review/**)"
---

# 差分と既存設計の整合を確かめる

明示的に頼まれたとき、または処理の配置、責務、依存、共通化の判断が必要な変更で使う。実装作業では関連する確認の後、`implementation-review` を行う場合はその前に実施する。

1. 対象差分、既存の設計方針、意図した例外を整理する。
2. 独立したレビュアーに、既存の設計を基準に差分を比較してもらう。
3. 明文化された規則と実装上の慣習を区別し、比較対象と根拠を確かめて採否を決める。共通の採否・再レビュー基準は [レビュー指摘の採否](references/review-judgment.md) と [再レビューの要否と範囲](references/review-followup.md) に従う。

## Claude Code の担当

比較できる実装がない場合、構造上の判断がない場合、同じ観点を `codebase-cleanup-workflow` で確認済みの場合は自動起動を省く。初回の担当は Sol と Opus。

## 対象を用意する

実行フォルダを作る。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/new-run.sh" <slug>
```

ユーザーが配置・書き方・仕組みを決めていたら、出力された `constraints.md` に記録する。実装の経緯、要件や他のレビュー結果は入力に入れない。共通手順に従って差分範囲を決め、依頼を作る。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/prepare.sh" [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] <実行フォルダ>
```

## レビューを実行する

`${CLAUDE_SKILL_DIR}/references/workflow.md` の共通手順を使う。初回は失敗した担当の代替を起動せず、成功した結果で判断する。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/review.sh" --effort "${CLAUDE_EFFORT}" <実行フォルダ>
```

初回の一方が失敗しても代替を呼ばず、得られた結果を判断する。

## 再レビュー

再レビューするときは `${CLAUDE_SKILL_DIR}/references/followup.md` に従う。修正箇所の確認は Sol 1 体、Sol が失敗した場合だけ Opus を起動する。設計上の選択を変えた場合は初回の組で全体を見直す。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/new-run.sh" --followup <初回の実行フォルダ> <slug>-r2
```
