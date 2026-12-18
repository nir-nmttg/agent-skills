# レビューの起動と記録

`agent-skills review` は `new-run` で今回の担当を `run.json` に固定し、`prepare` で資料・差分・変更後ファイル（`materials/source/`）・参照資料を `materials/` と `prompt.md` に固定する（生成物・ロックファイルは既定で差分から除外、小〜中規模の資料は `prompt.md` へ直接同梱）。通常レビューでは `exec` で作成・固定・並列実行を 1 コマンドにまとめられる（一部失敗時の再試行は `exec` を再実行せず同じ実行フォルダへ `run` を使う）。

| 対象 | 起動方法 | 結果の記録 |
| --- | --- | --- |
| 通常レビュー・全体見直し（`neon`・`opus`・`astra`） | `agent-skills review --product antigravity run <実行フォルダ> --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>]` で全担当を並列起動する（担当変更は `new-run --team <担当>`、一部実行は `run --only <担当>`。`--root-model` 未指定時は 4 段階の Gemini 既定扱い）。 | `<実行フォルダ>/<担当>/answer.md` と `status.json` に自動保存される。 |
| 修正箇所の再レビュー（`root`） | カスタムサブエージェント `followup-reviewer`（`model: inherit`・読み取り専用）を `invoke_subagent`（`Model` 省略）で起動する。`<実行フォルダ>` がワークスペース内で読める場合は `<実行フォルダ>/prompt.md` の絶対パスを渡し、ワークスペース外で読めない場合は固定済みの `prompt.md`・必須入力（`requirements.md`・`design.md`）・`fixes.md`・差分（`fix-diff.patch` / `design.diff`、存在すれば `staged-diff.patch` や参照資料）と `candidate_files` に対応する固定済みの `materials/source/` の変更後コードを依頼本文に含めて確認させる（本文に含められない固定資料は未確認として扱う）。 | `agent-skills review --product antigravity record <実行フォルダ> root [--answer-file <回答ファイル>] --effort <Rootの推論レベル> --model <Rootのモデル名>` で記録する（`--answer-file` 指定で保存と記録を 1 コマンド実行、または事前保存して省略可。`root` は親の推論レベルを維持。失敗時は `--failed --reason "<理由>"`）。 |

`run`・`record`・`exec` のコマンド出力で `prompt_sha256`・全体 `status`・予定した全担当の完了（成否・要求値・`root_family`・`effort_tier`・`effective_effort`）と `answer.md` パスを確認できれば `status.json` の再読を省ける（不足時は `status.json` を確認する）。サブエージェントの返答で既に保持している回答は `answer.md` を再読せず、未読の `answer.md` が複数ある場合は並列読取する。返答が得られなかった担当は未確認として報告し、一時障害で保存設定を変更しない。担当とタイムアウト目安は [担当と経路](reviewers.md)、再レビュー手順と入力制約は [再レビューの要否と範囲](review-followup.md) に従う。
