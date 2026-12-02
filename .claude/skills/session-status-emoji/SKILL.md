---
name: session-status-emoji
description: セッション名の先頭に作業の段階を表す絵文字（初期値 ✨、🛠️ 実装中など）を付けて更新し、並行セッションの状態をサイドバーでわかるようにする。「セッション名に状態の絵文字を付けて」などの依頼で使う。依頼がなくても、デスクトップアプリではすべてのセッションの最初のターンから使い、段階が変わるたびとターンの終わりに更新する。
allowed-tools: mcp__ccd_session_mgmt__get_session, mcp__ccd_session_mgmt__set_session_title
---

# セッション名に作業段階を付ける

Claude Code のデスクトップで、セッションの最初のターン、作業段階の変更時、`wrap_up` の前に使う。スキルの実体を基準に `${CLAUDE_SKILL_DIR}/../../../references/session-status-emoji.md` の表と優先順位を使う。参照できない場合は更新を省く。段階が変わらなければ読み直しや更新を省く。

1. `mcp__ccd_session_mgmt__get_session` に `session_id: "self"` を渡してタイトルを読む。ツールが見つからなければ ToolSearch で `get_session` と `set_session_title` を探し、使えなければ省く。
2. 自分が付けた絵文字と区切りだけを置き換え、タイトル本文やユーザーの絵文字を保つ。同じ状態なら更新しない。
3. `mcp__ccd_session_mgmt__set_session_title` に `session_id: "self"` と `🛠️ ｜元のタイトル` の形の `title` を渡す。変更を断られたら以後省く。サブエージェントからは使わず、更新自体は報告しない。
