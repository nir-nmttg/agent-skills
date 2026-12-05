# 担当の起動と結果の記録

`new-run.sh` が選んだ担当は実行フォルダの `reviewers.json` にある。各担当に同じ `prompt.md` を独立して渡す。

| 担当 | 起動方法 | 結果 |
| --- | --- | --- |
| Fable・Opus | Agent の `subagent_type` に `fable-reviewer` または `opus-reviewer` を指定し、`prompt.md` の絶対パスを渡す。`model` は省略し、`effort` は親に合わせる（空・`auto` は `high`）。 | Agent の返答を `<担当>/answer.md` に保存する |
| それ以外の担当 | スキル本文の `review.sh --only <担当> --effort "${CLAUDE_EFFORT}"` を実行する（空・`auto` は `high`、モデルの上限を超える場合はそのモデルの上限で実行される）。 | `<担当>/provider-result.json` で成否を確認し、成功時は `<担当>/answer.md` を読む |

`decisions.md` に担当別の成否と指摘の採否・根拠を残す。同じ原因の指摘はまとめ、返答が得られなかった担当は未確認として報告する。旧形式のフォルダを再開するときは [更新前の実行記録](reviewers.md) を使う。
