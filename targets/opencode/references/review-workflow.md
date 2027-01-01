# レビューの起動と記録

`agent-skills review --product opencode` は `new-run` で今回の担当を `run.json` に固定し、`prepare` で資料・差分・変更後ファイル（`materials/source/`）・参照資料を `materials/` と `prompt.md` に固定する（生成物・ロックファイルは既定で差分から除外、小〜中規模の資料は `prompt.md` へ直接同梱）。通常レビューでは `exec` で作成・固定・並列実行を 1 コマンドにまとめられる（一部失敗時の再試行は `exec` を再実行せず同じ実行フォルダへ `run` を使う）。

| 対象 | 起動方法 | 結果の記録 |
| --- | --- | --- |
| 通常レビュー・全体見直し（`astra`・`opus`・`neon`） | `agent-skills review --product opencode run <実行フォルダ> [--root-model <Rootのモデル名>] [--timeout <秒>]` で設定済み（または `--team` 指定）の外部 CLI 担当を並列起動する（担当変更は `new-run --team <担当>`、一部実行は `run --only <担当>`。推論ティアは `T3` 固定のため `--effort` は省略可）。 | `<実行フォルダ>/<担当>/answer.md` と `status.json` に自動保存される。 |
| 修正箇所の再レビュー（`root`） | `agent-skills review --product opencode exec changes <slug> --followup <前回の実行フォルダ> --fixes-file <修正内容ファイル> [--cd <dir>] --prepare-only` で再レビュー用の `<実行フォルダ>` を作成・固定したうえで、OpenCode の `subagent` ツールで `agent: "followup-reviewer"`（親モデル継承・読み取り専用）を **1 体だけ**起動する（`model` 引数は渡さない。ローカル LLM の並列稼働を防ぐため、完了通知 `<background-result kind="subagent">` を受け取るまで別のサブエージェントを起動しない）。ワークスペース外で `<実行フォルダ>/prompt.md` を読めない場合は、固定済みの `prompt.md`・`requirements.md`・`fixes.md`・差分（`fix-diff.patch`、存在すれば `staged-diff.patch` や参照資料）と `candidate_files` に対応する固定済みの `materials/source/` の変更後コードを依頼本文に含めて渡す（本文に含められない固定資料は未確認として扱う）。 | `agent-skills review --product opencode record <実行フォルダ> root [--answer-file <回答ファイル>] [--model <Rootのモデル名>]` で記録する（`--answer-file` 指定で保存と記録を 1 コマンド実行、または事前保存して省略可。`root` は親のモデルと推論レベルを維持。失敗時は `--failed --reason "<理由>"`）。 |

`shell` ツールの実行が時間超過でバックグラウンドへ自動移行した場合は、完了通知を待ち、同じコマンドを再実行しない。`run`・`record`・`exec` のコマンド出力で `prompt_sha256`・全体 `status`・予定した全担当の完了（成否・要求値・`root_family`・`effort_tier`・`effective_effort`）と `answer.md` パスを確認できれば `status.json` の再読を省ける（不足時は `status.json` を確認する）。サブエージェントの返答で既に保持している回答は `answer.md` を再読せず、未読の `answer.md` が複数ある場合は並列読取する。返答が得られなかった担当は未確認として報告し、一時障害で保存設定を変更しない。担当とタイムアウト目安は [担当と経路](reviewers.md)、再レビュー手順と入力制約は [再レビューの要否と範囲](review-followup.md) に従う。
