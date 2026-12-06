---
name: update-skills
description: "agent-skills の既定ブランチを更新し、Claude Code 用のリンクと導入確認の結果を表示する。"
disable-model-invocation: true
allowed-tools: "Bash(bash *update-skills/scripts/update.sh*)"
---

# スキル集を更新する

更新する対象は agent-skills のメイン checkout とその既定ブランチであり、利用先プロジェクトの checkout とは区別する。指定エージェントのリンクを更新し（他の登録済み製品の自管理リンク・Codex マーカー区間・不要になった自管理 CLI は自動解除される）、取り込み前後のコミットとリンクの変更、導入確認の結果を簡潔に報告する。

1. リモートの既定ブランチを確認し、agent-skills のメイン checkout がそのブランチ上で作業ツリーが clean の場合だけ fast-forward する。別ブランチ、未コミットの変更、fast-forward できない履歴、状態を確認できない場合は取り込みを見送る。更新できたときだけリンクを変更し、同じ checkout ではほかの Git 操作を並行しない。worktree からの呼び出しは可能ならメイン checkout に渡す。
2. 更新またはリンクに失敗・保留があれば、出力を現在の HEAD とリンク状態に照らして原因と理由を示す。リンク失敗は原因を解消してから同じコマンドで再試行し、既定ブランチと作業ツリーを再確認する。
3. 導入確認だけに失敗した場合やコマンド・認証が不足している場合は `check-skills` で扱う。ブランチの切替・退避・リセットを使った修復は別の依頼として扱う。

## Claude Code での実行

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/update.sh"
```
