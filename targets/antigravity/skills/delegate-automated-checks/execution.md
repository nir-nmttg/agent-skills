## Antigravity での実行

`invoke_subagent` で `TypeName: "delegate-checker"`・`Workspace: "inherit"` を指定する（定義の `{{agent_model:delegate-checker}}` を使うため `Model` 引数は省略する）。対象（`--cd <dir>` 等）がワークスペース外の場合や専用定義が使えない場合は Root が直接確認する。

ログ保存先はサンドボックスから書き込める `/tmp` 配下に実行ごとに用意する。CI ログは Root がホスト側で `gh` を使って取得し、保存したファイルを渡す。
