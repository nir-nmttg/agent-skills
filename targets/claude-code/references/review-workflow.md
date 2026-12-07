# レビューの起動と記録

`scripts/review.py` は `new-run` で今回の担当を `run.json` に固定し、`prepare` で資料・差分・変更後ファイル（通常は `materials/repo/`、スナップショット省略時は `materials/source/`）・参照資料を `materials/` と `prompt.md` に固定する（生成物・ロックファイルは既定で差分とスナップショットから除外、小〜中規模の主要資料は `prompt.md` へ直接同梱）。`exec --prepare-only` で作成と固定を 1 コマンドにまとめられる（一部失敗時の再試行は `exec` を再実行せず同じ実行フォルダへ `run` を使う。ただし旧 run に未完了の `fable` があり現セッションでユーザーからの Fable 指定がない場合は再開（`run`・`fable-reviewer` の起動）せず [再レビューの要否と範囲](review-followup.md) に従う）。

`run.json` の `reviewers` に対し、同じ `prompt.md` を使って自社担当（Agent ツール）と外部 CLI 担当を同じターンで並列起動する。

| 担当 | 起動方法 | 結果の記録 |
| --- | --- | --- |
| Fable・Opus・Sonnet | 担当名 `<担当>` に対応する Agent の `subagent_type`（`fable-reviewer`・`opus-reviewer`・`sonnet-reviewer`）を指定し、`prompt.md` の絶対パスを渡す。`model` は省略し、`effort` は親に合わせる（空・`auto` は `high`、`ultra` は `max`）。 | `review.py record <実行フォルダ> <担当> --answer-file - --effort "${CLAUDE_EFFORT}"`（標準入力 `-` または `--answer-file <ファイル>` で保存と `status.json` 記録を 1 コマンド実行。先に `<実行フォルダ>/<担当>/answer.md` へ保存して `--answer-file` 省略も可。失敗時は `--failed --reason "<理由>"`）。 |
| `root`（修正箇所の再レビュー） | Agent の `subagent_type` に `followup-reviewer`（親モデル継承・読み取り専用）を指定し、`prompt.md` の絶対パスを渡す。`model` は省略し、`effort` は親に合わせる（空・`auto` は `high`）。 | `review.py record <実行フォルダ> root --answer-file - --effort "${CLAUDE_EFFORT}" [--model <Rootのモデル名>]`（標準入力 `-` または `--answer-file <ファイル>` で保存と記録を 1 コマンド実行。事前保存して省略も可。失敗時は `--failed --reason "<理由>"`）。 |
| それ以外の担当 | `python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/review.py" run <実行フォルダ> --effort "${CLAUDE_EFFORT}" [--timeout <秒>]`（単独指定時は `--only <担当>`）を実行する。 | `<実行フォルダ>/<担当>/answer.md` と `status.json` に自動保存される。 |

`run`・`record`・`exec` のコマンド出力で全体 `status`・`prompt_sha256`・予定した担当全員の必須項目（成否・要求値・Root 系統 `root_family`・内部ティア `effort_tier`・適用値 `effective_effort`・完了 `answer.md` パス）を確認できた場合は、`status.json` の追加読取を省略できる（並列途中の出力しかなく全担当完了を確認できない場合は従来どおり `status.json` を確認する）。完了した担当の `answer.md` が複数ある場合は同一ターンで並列読取する。混合チームでは、ネイティブ担当の回答はサブエージェントの戻り値として既に Root が保持しているため、`record` 実行と外部 CLI 担当の `answer.md` 読取を同一ターンで並列実行し、自社担当の `answer.md` の再読は省く。返答が得られなかった担当は未確認として報告し、一時障害で保存設定を変更しない。推論レベルの変換規則は [担当と経路](reviewers.md)、修正後の再レビュー手順と入力制約は [再レビューの要否と範囲](review-followup.md) に従う。
