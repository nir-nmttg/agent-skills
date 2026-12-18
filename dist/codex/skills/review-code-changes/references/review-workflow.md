# レビューの起動と記録

`agent-skills review` は `new-run` で今回の担当を `run.json` に固定し、`prepare` で資料・差分・変更後ファイル（`materials/source/`）・参照資料を `materials/` と `prompt.md` に固定する（生成物・ロックファイルは既定で差分から除外、小〜中規模の資料は `prompt.md` へ直接同梱）。`exec --prepare-only` で作成と固定を 1 コマンドにまとめられる。

`run.json` の `reviewers` に対し、同じ `prompt.md` を使って自社担当（サブエージェント）と外部 CLI 担当を同じターンで並列起動する。再試行は同じ実行フォルダで未完了の担当に限り、外部 CLI は `run`、サブエージェントは再起動後に `record` を使う。

| 担当 | 起動方法 | 結果の記録 |
| --- | --- | --- |
| Astra | サブエージェント `astra-reviewer` に `<実行フォルダ>/prompt.md` の絶対パスを渡し、`reasoning_effort` を Root と同じ値にする（比較用の追加コードは `--reference` で全担当の入力に含める）。 | `agent-skills review --product codex record <実行フォルダ> astra [--answer-file <回答ファイル>] [--effort <level>]` で記録する（`--answer-file` 指定で保存と記録を 1 コマンド実行、または事前保存して省略可。失敗時は `--failed --reason "<理由>"`）。 |
| `root`（修正箇所の再レビュー） | サブエージェント `followup-reviewer`（親モデル継承・読み取り専用）に `<実行フォルダ>/prompt.md` の絶対パスを渡し、`reasoning_effort` を Root と同じ値にする。 | `agent-skills review --product codex record <実行フォルダ> root [--answer-file <回答ファイル>] [--effort <level>] [--model <Rootのモデル名>]` で記録する（`--answer-file` 指定で保存と記録を 1 コマンド実行、または事前保存して省略可。失敗時は `--failed --reason "<理由>"`）。 |
| それ以外の担当 | `agent-skills review --product codex run <実行フォルダ> [--only <担当>] [--effort <level>] [--timeout <秒>]` を実行する（推論レベルは `CODEX_THREAD_ID` から自動取得、不可時は `--effort`）。 | `<実行フォルダ>/<担当>/answer.md` と `status.json` に自動保存される。 |

`run`・`record`・`exec` のコマンド出力で `prompt_sha256`・全体 `status`・予定した全担当の完了（成否・要求値・`root_family`・`effort_tier`・`effective_effort`）と `answer.md` パスを確認できれば `status.json` の再読を省ける（不足時は `status.json` を確認する）。サブエージェントの返答で既に保持している回答は `answer.md` を再読せず、未読の `answer.md` が複数ある場合は並列読取し、`record` とも並列に進められる。返答が得られなかった担当は未確認として報告し、一時障害で保存設定を変更しない。担当とタイムアウト目安は [担当と経路](reviewers.md)、再レビュー手順と入力制約は [再レビューの要否と範囲](review-followup.md) に従う。
