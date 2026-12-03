## 今のフォルダの状態

!`bash "${CLAUDE_SKILL_DIR}/scripts/state.sh" 2>&1`

このセッションから始めた作業は、使える場合に `mcp__ccd_session_mgmt__list_sessions` の `linked: true` を使って確認する。画面の確認に環境の作り直しが必要なときは `${CLAUDE_SKILL_DIR}/../ui-behavior-check/references/rebuild.md` に沿って影響と戻し方を示す。

デスクトップでは報告直前に `mcp__ccd_turn__wrap_up` を使う。ボタンのラベルは次の返事として選べる範囲が分かる短い日本語にし、先頭に `/`・`!` を使わない。ボタンがなければ文章で返事を受ける。残りがなければ選択肢を付けない。
