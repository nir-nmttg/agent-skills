## Claude Code での実行

`mcp__ccd_session_mgmt__get_session` に `session_id: "self"` を渡してタイトルを読む。ツールが見つからなければ ToolSearch で `get_session` と `set_session_title` を探し、使えなければ省く。`mcp__ccd_session_mgmt__set_session_title` に `session_id: "self"` と `🛠️ ｜元のタイトル` の形の `title` を渡す。ターンの終了前は `wrap_up` の前に更新する。
