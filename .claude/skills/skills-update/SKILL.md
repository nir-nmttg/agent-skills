---
name: skills-update
description: agent-skills の既定ブランチを更新し、Claude Code 用のリンクと導入確認の結果を表示する。
disable-model-invocation: true
allowed-tools: Bash(bash *skills-update/scripts/update.sh*)
---

# Claude Code のスキルを更新する

`bash "${CLAUDE_SKILL_DIR}/scripts/update.sh"` を一度実行し、更新前後のコミット、Claude Code 用リンクの変更、導入確認の結果を伝える。

取り込みやリンクを見送った場合は理由を示す。途中で止まった場合は出力と現在の HEAD・リンクを照合する。リンクに失敗した場合は、原因を解消してから同じ更新コマンドで再試行し、既定ブランチと作業ツリーを改めて確認する。確認だけに失敗した場合や、コマンド・認証の不足は `/skills-preflight` で扱う。
