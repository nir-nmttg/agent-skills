---
name: skills-preflight
description: Claude Code 用スキルのコマンド・ログイン・リンクを確認し、不足するコマンドやリンクは了承を得て導入する。
disable-model-invocation: true
allowed-tools: Bash(bash *skills-preflight/scripts/check.sh*)
---

# Claude Code のスキルを使う準備を確認する

## 確認結果

!`bash "${CLAUDE_SKILL_DIR}/scripts/check.sh" 2>&1`

1. 結果の表と不足への対処を示す。結果が空か実行エラーの場合は `bash "${CLAUDE_SKILL_DIR}/scripts/check.sh"` で取り直す。
2. 「Claude が実行できるコマンド」がある場合だけ、その内容と影響を示して一度了承を得る。了承を受けたコマンドを実行し、同じ確認スクリプトで結果を確かめる。
3. 残った不足は該当する対処方法を案内する。ログインやパスワード入力はユーザーが行う。サブエージェントを初めてリンクした場合は、新しいセッションから使えることを伝える。
