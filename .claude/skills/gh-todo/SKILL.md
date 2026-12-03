---
name: gh-todo
description: GitHub のレビュー依頼、返信待ちのメンション、担当 Issue・PR を組織別の一覧にする。
disable-model-invocation: true
argument-hint: "[org:<組織> | repo:<所有者>/<名前>] [種類]"
allowed-tools: Bash(bash *gh-todo/scripts/todo.sh*)
---

# 自分宛ての仕事を一覧にする

引数: $ARGUMENTS

1. `bash "${CLAUDE_SKILL_DIR}/scripts/todo.sh"` を実行する。指定された組織・リポジトリは `org:<組織>` または `repo:<所有者>/<名前>` の引数として検索時に渡す。取得できなければ理由を伝える。
2. 組織別の表を、リンクとステータスを保って表示する。種類の指定があれば行を絞り、件数と各グループの先頭のリポジトリ名を合わせる。メンションは直近14日間の取得範囲で判断し、結果に表示上限があれば添える。
3. 返信待ち、再レビュー依頼、修正依頼や CI 失敗のある担当 PR など、優先して見る項目があれば最大3件を挙げる。
