## Claude Code の担当と実行ファイル

既定は Astra と Fable。自動レビューでは同じ設計を確認済みの担当側を省き、明示レビューでは再実行する。「Sol で」「Opus で」は同じ側を置換する。`--only astra|sol|fable|opus` または「〇〇だけ」で一人を選び、「Codex だけ」は Astra を指定したものとして扱う。無効な `--only` は通知して止める。失敗時は `references/reviewers.md` の担当に一度だけ代替し、全員失敗でも未レビューの記録を付けて案を提示できる。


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

`${CLAUDE_SKILL_DIR}/references/workflow.md` の共通手順を使う。Codex の担当がある場合だけ、選んだモデルを渡す。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/review.sh" --model <gpt-6.2-astra|gpt-6.2-sol> --effort "${CLAUDE_EFFORT}" <実行フォルダ>
```

## 再レビュー

再レビューするときは `${CLAUDE_SKILL_DIR}/references/followup.md` に従う。確認の担当は Astra 1 体（指定があればその担当）。

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/new-run.sh" --followup <直前の実行フォルダ> <slug>-r<回>
```
