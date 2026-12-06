# レビューの起動と記録

`agent-skills review` は `new-run` で今回の担当を `run.json` に固定し、`prepare` で資料・差分・変更後ファイル・参照資料を `materials/` と軽量な `prompt.md` に固定する。

`run.json` の `reviewers` に対し、`agent-skills review run <実行フォルダ> --effort <Rootの推論レベル>` で全担当を並列起動する。担当を単独や任意の組み合わせに変える場合は `new-run --team <担当>` で指定し、`run --only <担当>` は固定済み一覧の実行対象を絞るときに使う。

`status.json` で予定した担当全員の成否・入力ハッシュ・適用された推論レベルを確認し、完了した担当の `answer.md` を読む。同じ入力で再実行すると未完了の担当だけが対象になる。返答が得られなかった担当は未確認として報告し、一時障害で保存設定を変更しない。修正後の再レビュー手順と入力制約は [再レビューの要否と範囲](review-followup.md) に従う。
