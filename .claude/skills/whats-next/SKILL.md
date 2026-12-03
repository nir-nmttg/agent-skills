---
name: whats-next
description: 現在のセッションと Git・PR の状態から、次の行動を一つ提案し、承認された範囲で続行する。
disable-model-invocation: true
argument-hint: "[補足]"
allowed-tools: Bash(bash *whats-next/scripts/state.sh*), mcp__ccd_session_mgmt__list_sessions
---

# 次にやることを提案する

引数: $ARGUMENTS

## 今のフォルダの状態

!`bash "${CLAUDE_SKILL_DIR}/scripts/state.sh" 2>&1`

## 提案の作り方

1. 会話の目的・残り・待ちを、上の Git・PR の状態と照合する。このセッションから始めた作業は、利用できれば `mcp__ccd_session_mgmt__list_sessions`（`linked: true`）で確かめる。取得できなかった状態は未確認とする。
2. 補足の範囲や上限を踏まえ、作業を進める行動を一つ選ぶ。担当、理由、どこで止めるかを伝える。ユーザーの判断が必要なら選択肢とおすすめを示す。残りがなければ完了を伝える。
3. このターンは提案まで。コミット・push・PR・マージ・削除や外部送信を含む場合は範囲を明記し、次のターンで承認された範囲を実行する。PR の作成を提案するときは、作成までかマージまでかを選べるようにする。マージはスキルの実体から `${CLAUDE_SKILL_DIR}/../../../references/pr-merge.md` を読み、条件を確認できた場合だけ行う。
4. 画面の確認に環境の作り直しが必要な場合だけ、`${CLAUDE_SKILL_DIR}/../ui-behavior-check/references/rebuild.md` に沿って影響と戻し方を示す。

デスクトップでは報告直前に `mcp__ccd_turn__wrap_up` を使う。ボタンのラベルが次の返事になるので、選べる範囲が分かる短い日本語にする（例「PR まで」「マージまで」）。ラベルの先頭に `/`・`!` は使わない。ボタンがなければ文章で返事を受ける。残りがなければ選択肢は付けない。
