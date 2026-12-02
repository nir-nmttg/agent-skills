---
name: implementation-cross-review
description: Claude の実装（git の差分）を GPT-6.2 Sol と Opus 5.5（状態・保存・外部送信・戻せない操作に触れる変更は Astra と Fable）にレビューさせて直す。「実装をレビューして」「Fable でレビューして」などの依頼で使う。依頼がなくても、動作が変わりうる変更と文書の変更は、完了報告・コミット・PR の前に使い、迷ったら使う（除外は本文）。
argument-hint: "[--only astra|sol|fable|opus] [--base <ref> | --commit <sha> | --uncommitted] [補足]"
allowed-tools: Bash(bash *implementation-cross-review/scripts/new-run.sh*), Bash(bash *implementation-cross-review/scripts/prepare.sh*), Bash(bash *implementation-cross-review/scripts/review.sh*), mcp__ccd_session_mgmt__get_usage, Read, Grep, Glob, Write(//**/artifacts/implementation-cross-review/**), Edit(//**/artifacts/implementation-cross-review/**)
---

# 実装のクロスレビュー

引数: $ARGUMENTS
Claude の推論レベル: ${CLAUDE_EFFORT}

## 自分の判断で使うとき

動作・テスト・スキル指示・文書の意味が変わる差分で、不具合や要件とのずれを見つけられる場合に使う。Haiku に書かせた変更は統合後にレビューする。意味を変えない修正、依存の版だけを変える変更、Git 以外の対象、ユーザーが省くよう頼んだ場合は自動起動を省く。

実装作業の一環では関連するテスト・型チェック・lint の後に行う。担当は haiku-check の基準で決める。確認ができなければ理由を報告してレビューを進める。設計適合や画面確認も必要なら先に行う。テストの結果はレビュアーに渡さない。

## レビュアーの決め方

- 基本は **Sol と Opus**。非同期の状態変化、保存・削除・移行、外部呼び出し、秘密情報・権限、戻せない操作に触れるコード・実行設定は **Astra と Fable**。テスト・文書・プロンプトだけなら基本の組（権限・hook の設定変更は実行設定として判断する）。
- `--only astra|sol|fable|opus` または「〇〇だけ」は指定担当だけ。「Codex だけ」は組の Codex 側だけ。無効な値は知らせて止める。「〇〇で」の指定は、そのモデルを含む組を使う。
- 同じ変更を同じ組で確認済みなら自動起動を省く。明示的なレビュー依頼では再実行する。失敗時は `${CLAUDE_SKILL_DIR}/references/reviewers.md` に従う。

## 対象を用意する

実行フォルダを作る。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/new-run.sh" <slug>
```

出力された `requirements.md` に依頼、受け入れ条件（R1、R2…）、ユーザーの決定、既存の制約・既知の限界を書く。実装の経緯、テスト結果、別のレビューの指摘は入れない。共通手順に従って対象範囲を決め、依頼を用意する。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/prepare.sh" [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] <実行フォルダ>
```

## レビューを実行する

`${CLAUDE_SKILL_DIR}/references/workflow.md` の共通手順を使う。Codex の担当がある場合だけ、選んだモデルを渡す。結果が一件もなく Haiku に書かせた変更がある場合は、未レビューと明記し、完了を保留してユーザーに確認する。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/review.sh" --model <gpt-6.2-sol|gpt-6.2-astra> --effort "${CLAUDE_EFFORT}" <実行フォルダ>
```

## 判断する

要件との食い違いと指摘が起きる条件を対象コードで確かめ、スキルの実体を基準に `${CLAUDE_SKILL_DIR}/../../../references/review-judgment.md` を読んで採否を決める。上位の組を使った理由を `decisions.md` に残す。採用した指摘の確認に必要なテストを足し、それ以外のテスト不足は `decisions.md` に記録して報告では件数にまとめる。

この会話の実装の続きなら採用した指摘を修正し、影響範囲を確認する。レビューだけの依頼、他者の変更、設計やユーザーの決定を変える指摘は修正案として示す。

## 再レビュー

要否・範囲・上限はスキルの実体を基準に `${CLAUDE_SKILL_DIR}/../../../references/review-followup.md` を読む。再レビューするときは `${CLAUDE_SKILL_DIR}/references/followup.md` に従う。初回に結果を返した GPT モデル 1 体を使う。GPT が結果を返さなければ最初の組の GPT モデル、担当を一人に指定されていればその担当を使う。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/new-run.sh" --followup <初回の実行フォルダ> <slug>-r2
```
