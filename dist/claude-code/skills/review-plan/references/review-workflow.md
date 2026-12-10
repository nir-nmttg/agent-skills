# レビューの起動と記録

`scripts/review.py` は `new-run` で今回の担当を `run.json` に固定し、`prepare` で資料・差分・変更後ファイル（`materials/source/`）・参照資料を `materials/` と `prompt.md` に固定する（生成物・ロックファイルは既定で差分から除外、小〜中規模の資料は `prompt.md` へ直接同梱）。`exec --prepare-only` で作成と固定を 1 コマンドにまとめられる（一部失敗時の再試行は `exec` を再実行せず同じ実行フォルダへ `run` を使う）。

`run.json` の `reviewers` に対し、同じ `prompt.md` を使って自社担当（Agent ツール）と外部 CLI 担当を同じターンで並列起動する。

| 担当 | 起動方法 | 結果の記録 |
| --- | --- | --- |
| Fable・Opus | 担当名 `<担当>` に対応する Agent の `subagent_type`（`fable-reviewer`・`opus-reviewer`）を指定し、`prompt.md` の絶対パスを渡す。`model` は省略し、`effort` は親に合わせる（空・`auto` は `high`、`ultra` は `max`）。 | `python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" record <実行フォルダ> <担当> --answer-file - --effort "${CLAUDE_EFFORT}"`（標準入力 `-` または `--answer-file <ファイル>` で保存と `status.json` 記録を 1 コマンド実行。先に `<実行フォルダ>/<担当>/answer.md` へ保存して `--answer-file` 省略も可。失敗時は `--failed --reason "<理由>"`）。 |
| `root`（修正箇所の再レビュー） | Agent の `subagent_type` に `followup-reviewer`（親モデル継承・読み取り専用）を指定し、`prompt.md` の絶対パスを渡す。`model` は省略し、`effort` は親に合わせる（空・`auto` は `high`）。 | `python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" record <実行フォルダ> root --answer-file - --effort "${CLAUDE_EFFORT}" [--model <Rootのモデル名>]`（標準入力 `-` または `--answer-file <ファイル>` で保存と記録を 1 コマンド実行。事前保存して省略も可。失敗時は `--failed --reason "<理由>"`）。 |
| それ以外の担当 | `python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" run <実行フォルダ> --effort "${CLAUDE_EFFORT}" [--timeout <秒>]`（単独指定時は `--only <担当>`）を実行する。 | `<実行フォルダ>/<担当>/answer.md` と `status.json` に自動保存される。 |

コマンド出力で `prompt_sha256`・全体 `status`・予定した全担当の完了（成否・要求値・`root_family`・`effort_tier`・`effective_effort`）と `answer.md` パスを確認できれば `status.json` の再読を省ける（不足時は `status.json` を確認する）。ネイティブ担当の回答はサブエージェントの返答で保持済みのため `answer.md` を再読しなくてよい（混合チームでは `record` と外部担当の `answer.md` 読取を並行してよい）。返答が得られなかった担当は未確認として報告し、一時障害で保存設定を変更しない。担当とタイムアウト目安は [担当と経路](reviewers.md)、再レビュー手順と入力制約は [再レビューの要否と範囲](review-followup.md) に従う。
