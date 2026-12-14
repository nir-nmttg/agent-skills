## Antigravity での実行

ワークスペース外の対象は Root が直接確認する。ワークスペース内では `invoke_subagent` で `TypeName: "delegate-explorer"`・`Workspace: "inherit"` を指定し、対象の絶対パスを渡す（定義の `{{agent_model:delegate-explorer}}` を使うため `Model` 引数は省略する）。専用定義が使えない場合は組み込みの `research` サブエージェント（`Model: "flash"`）か Root が調べる。
