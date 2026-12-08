# レビューの起動と記録

`agent-skills review` は `new-run` で今回の担当を `run.json` に固定し、`prepare` で資料・差分・変更後ファイル（`materials/source/`）・参照資料を `materials/` と `prompt.md` に固定する（生成物・ロックファイルは既定で差分から除外、小〜中規模の資料は `prompt.md` へ直接同梱）。通常レビューでは `exec` で作成・固定・並列実行を 1 コマンドにまとめられる（一部失敗時の再試行は `exec` を再実行せず同じ実行フォルダへ `run` を使う）。

| 対象 | 起動方法 | 結果の記録 |
| --- | --- | --- |
| 通常レビュー・全体見直し（`carbon`・`neon`・`fable`・`opus`・`astra`・`sol`） | `agent-skills review run <実行フォルダ> --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>]` で全担当を並列起動する（担当を変える場合は `new-run --team <担当>`、固定済み一覧から絞る場合は `run --only <担当>`）。ティア変換と記録の正確さのため `--root-model <Rootのモデル名>` を渡す（未指定時は 4 段階の Gemini 既定扱い）。 | `<実行フォルダ>/<担当>/answer.md` と `status.json` に自動保存される。 |
| 修正箇所の再レビュー（`root`） | カスタムサブエージェント `followup-reviewer`（`model: inherit`・読み取り専用）を `invoke_subagent`（`Model` 省略）で起動する。`<実行フォルダ>` がワークスペース内で読める場合は `<実行フォルダ>/prompt.md` の絶対パスを渡し、ワークスペース外で読めない場合は固定済みの `prompt.md`・必須入力（`requirements.md`・`design.md`）・`fixes.md`・差分（`fix-diff.patch` / `design.diff`、存在すれば `staged-diff.patch` や参照資料）と `candidate_files` に対応する固定済みの `materials/source/` の変更後コードを依頼本文に含めて確認させる（本文に含められない固定資料は未確認として扱う）。 | `agent-skills review record <実行フォルダ> root [--answer-file <回答ファイル>] --effort <Rootの推論レベル> --model <Rootのモデル名>` で記録する（`--answer-file` に回答ファイルパスを渡すと保存と `status.json` 記録を 1 コマンドで行える。先に `<実行フォルダ>/root/answer.md` へ保存して `--answer-file` 省略も可。`--model <Rootのモデル名>` も渡し、`root` は変換表を通さず親の推論レベルを維持する。失敗時は `--failed --reason "<理由>"`）。 |

`run`・`record`・`exec` のコマンド出力で全体 `status`・`prompt_sha256`（入力ハッシュ）・予定した担当全員の必須項目（成否・要求値・Root 系統 `root_family`・内部ティア `effort_tier`・適用値 `effective_effort`・完了 `answer.md` パス）を確認できた場合は、`status.json` の追加読取を省略できる（並列途中の出力しかなく全担当完了を確認できない場合は従来どおり `status.json` を確認する）。完了した担当の `answer.md` が複数ある場合は同一ターンで並列読取する（`root` 再レビュー時はサブエージェントの戻り値として回答を既に保持しているため、自身の `answer.md` 再読は省ける）。同じ入力で再実行すると未完了の担当だけが対象になる。返答が得られなかった担当は未確認として報告し、一時障害で保存設定を変更しない。推論レベルの変換規則は [担当と経路](reviewers.md)、修正後の再レビュー手順と入力制約は [再レビューの要否と範囲](review-followup.md) に従う。
