## Claude Code での実行

現在のフォルダの Git・PR 状態は shell expansion で取得する。

!`bash "${CLAUDE_SKILL_DIR}/scripts/git-pr-state.sh" 2>&1`

このセッションから始めた作業は、使える場合に `mcp__ccd_session_mgmt__list_sessions` の `linked: true` を使って確認する。デスクトップで使える場合は報告直前に `mcp__ccd_turn__wrap_up` を使い、ボタンラベルは先頭に `/`・`!` を付けない短い日本語にする。残りがなければ選択肢を付けない。
