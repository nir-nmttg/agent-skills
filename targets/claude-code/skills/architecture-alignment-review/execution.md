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
