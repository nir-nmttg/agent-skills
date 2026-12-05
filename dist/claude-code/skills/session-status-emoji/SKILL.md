---
name: session-status-emoji
description: "Claude Code デスクトップのセッション名に作業段階の絵文字を付ける。初回・段階変更・ターン終了時に使う。"
allowed-tools: "mcp__ccd_session_mgmt__get_session, mcp__ccd_session_mgmt__set_session_title"
---

# チャット名に作業段階の絵文字を付ける

デスクトップのメインチャットで、最初のターン、作業段階が変わったとき、各ターンの終了前に使う。サブエージェントのチャット名は更新しない。

[状態絵文字の基準](references/session-status-emoji.md) の表と優先順位から状態を選ぶ。新しい依頼が来たら作業中の段階に戻す。参照できない場合は更新を省く。自分が付けた状態絵文字と区切りだけを置き換え、タイトル本文やユーザーが付けた絵文字は保つ。同じ状態なら何もしない。更新を断られたら、そのチャットでは以後更新しない。

対象が特定できない場合やツールを使えない場合は更新を省く。タイトルの更新自体は報告しない。

## Claude Code での実行

`mcp__ccd_session_mgmt__get_session` に `session_id: "self"` を渡してタイトルを読む。ツールが見つからなければ ToolSearch で `get_session` と `set_session_title` を探し、使えなければ省く。`mcp__ccd_session_mgmt__set_session_title` に `session_id: "self"` と `🛠️ ｜元のタイトル` の形の `title` を渡す。ターンの終了前は `wrap_up` の前に更新する。
