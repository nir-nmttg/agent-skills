---
name: architecture-alignment-cross-review
description: Claude の実装（git の差分）が対象プロジェクトの既存の設計（置き場所・責務・依存の向き・共通の仕組み）に沿っているかを GPT-6.2 Sol と Opus 5.5 に確かめさせて直す。「既存の設計に沿っているか見て」などの依頼で使う。依頼がなくても、構造を選ぶ実装はテストの後・implementation-cross-review の前に使う。
argument-hint: "[--base <ref> | --commit <sha> | --uncommitted] [補足]"
allowed-tools: Bash(bash *architecture-alignment-cross-review/scripts/new-run.sh*), Bash(bash *architecture-alignment-cross-review/scripts/prepare.sh*), Bash(bash *architecture-alignment-cross-review/scripts/review.sh*), Read, Grep, Glob, Write(//**/artifacts/architecture-alignment-cross-review/**), Edit(//**/artifacts/architecture-alignment-cross-review/**)
---

# Sol と Opus による設計への適合のレビュー

引数: $ARGUMENTS
Claude の推論レベル: ${CLAUDE_EFFORT}

処理の配置・責務・依存・共通処理が既存の設計に沿うかを **Sol と Opus** に確認させる。明示依頼か、構造の判断を含む変更で使う。比べる実装がない、構造を選ばない変更、同じ観点を codebase-cleanup-workflow の工程で扱う場合は自動起動を省く。

実装の一環なら、関連する確認（担当は haiku-check の基準）の後、画面・実装レビューも使う場合はその前に行う。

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

`${CLAUDE_SKILL_DIR}/../implementation-cross-review/references/workflow.md` の共通手順を使う。初回は失敗した担当の代替を起動せず、成功した結果で判断する。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/review.sh" --effort "${CLAUDE_EFFORT}" <実行フォルダ>
```

## 判断する

採否はスキルの実体を基準に `${CLAUDE_SKILL_DIR}/../../../references/review-judgment.md` の共通基準と「設計適合レビュー」に従う。方針が並存する場合は文書と履歴で現在の方針を確かめる。

この会話の実装の続きなら、既存の振る舞いを保って修正し、影響範囲を確認する。レビューだけの依頼や他者の変更には修正案を示す。

## 再レビュー

要否・範囲・上限はスキルの実体を基準に `${CLAUDE_SKILL_DIR}/../../../references/review-followup.md` を読む。再レビューするときは `${CLAUDE_SKILL_DIR}/references/followup.md` に従う。修正箇所の確認は Sol 1 体、Sol が失敗した場合だけ Opus を起動する。設計上の選択を変えた場合は初回の組で全体を見直す。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/new-run.sh" --followup <初回の実行フォルダ> <slug>-r2
```
