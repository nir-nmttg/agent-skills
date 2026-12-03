---
name: implementation-review
description: "動作や説明の意味が変わる差分を、完了報告・コミット・PR の前に Sol と Opus がレビューする。高リスクの変更は Astra と Fable が担当する。"
argument-hint: "[--only astra|sol|fable|opus] [--base <ref> | --commit <sha> | --uncommitted] [補足]"
allowed-tools: "Bash(bash *implementation-review/scripts/new-run.sh*), Bash(bash *implementation-review/scripts/prepare.sh*), Bash(bash *implementation-review/scripts/review.sh*), mcp__ccd_session_mgmt__get_usage, Read, Grep, Glob, Write(//**/artifacts/implementation-review/claude/**), Edit(//**/artifacts/implementation-review/claude/**), Write(//**/artifacts/implementation-cross-review/**), Edit(//**/artifacts/implementation-cross-review/**)"
---

# 実装の差分をレビューする

動作、テスト、スキル指示、文書の意味が変わり、差分から不具合・回帰・要件漏れを見つけられるときに使う。差分に判断材料がない場合、意味を変えない修正、Git 管理外の対象、またはユーザーが省くよう頼んだ場合は自動起動を省く。

実装作業では必要なテスト・型チェック・lint の後、完了報告・コミット・PR の前に行う。

1. 要件、差分の範囲、確認内容をまとめ、リスクに応じた独立レビュアーを選ぶ。
2. 要件との食い違いと指摘が起きる条件・影響を対象コードで調べる。採否は [レビュー指摘の採否](references/review-judgment.md) に従い、判断と必要な追試を記録する。
3. 採用した指摘を直したら影響範囲を確かめる。再レビューの要否・範囲・上限は [再レビューの要否と範囲](references/review-followup.md) を使う。

## Claude Code の担当と実行ファイル

確認の実行先は `delegate-verification` の選択基準に合わせる。画面確認・設計適合レビューも対象なら先に終える。確認できなかった項目は理由を記録し、そのままレビューを進める。

通常は Sol と Opus。非同期状態変更、保存・削除・移行、外部呼び出し、秘密・権限、取り消せない操作を含むコードや実行設定は Astra と Fable を選ぶ。テスト・文書・プロンプトだけなら通常の組を使い、権限・hook 設定は実行設定として分類する。`--only astra|sol|fable|opus` または「〇〇だけ」は一人の指定、「Codex だけ」は選択中の組の Codex 側。「〇〇で」はその担当を含む組を使い、不正な値は知らせて止める。同じ差分を同じ組で確認済みなら自動では繰り返さず、明示依頼では再実行する。代替は `references/reviewers.md` に従う。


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

上位の組を選んだ理由と、採用指摘の確認以外で不足しているテストを `decisions.md` に残す。報告には不足件数を記す。

## 再レビュー

再レビューするときは `${CLAUDE_SKILL_DIR}/references/followup.md` に従う。初回に結果を返した GPT モデル 1 体を使う。GPT が結果を返さなければ最初の組の GPT モデル、担当を一人に指定されていればその担当を使う。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/new-run.sh" --followup <初回の実行フォルダ> <slug>-r2
```
