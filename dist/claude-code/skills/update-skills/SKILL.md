---
name: update-skills
description: "agent-skills の既定ブランチを更新し、導入済み全製品のリンク再同期と Claude Code の導入確認結果を表示する。"
disable-model-invocation: true
allowed-tools: "Bash(bash *update-skills/scripts/update.sh*)"
---

# スキル集を更新する

更新対象は agent-skills のメイン checkout とその既定ブランチであり、利用先プロジェクトとは区別する。更新コマンドを実行し、取り込み前後のコミット・導入済み全製品のリンク変更・旧ルールの解除案内があればその内容・導入確認の結果を簡潔に報告する。

1. 更新コマンドを実行する（同じ checkout では他の Git 操作を並行しない）。
2. 見送り・保留・失敗時はブランチ切替・退避・リセットによる修復をせず理由を伝える。リンク失敗は原因解消後に同じコマンドで再実行する。
3. 導入確認のみの失敗やコマンド・認証の不足は `check-skills` で扱う。

## Claude Code での実行

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/update.sh"
```
