## Antigravity での実行

広い読み取り専用の探索を、`invoke_subagent` で `TypeName: "delegate-explorer"`・`Workspace: "inherit"` を指定して任せる（定義の `{{agent_model:delegate-explorer}}` を使うため `Model` 引数は省略する）。対象ディレクトリ（`--cd <dir>` 等）が現在のワークスペース内のディレクトリならその絶対パスを対象として渡し、現在のワークスペース外を指す場合はサブエージェントへ委任せず親エージェントが直接確認する。専用定義を利用できない場合は、組み込みの `research` サブエージェント（`Model: "flash"`）を使うか、親エージェントが直接確認する。
