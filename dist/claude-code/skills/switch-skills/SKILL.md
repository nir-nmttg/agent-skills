---
name: switch-skills
description: "スキルとサブエージェントのリンクを指定した製品に切り替え、導入状態を確認する。"
disable-model-invocation: true
argument-hint: "[claude|codex|antigravity]"
allowed-tools: "Bash(bash *switch-skills/scripts/switch.sh *)"
---

# スキルの利用先を切り替える

手元の配布物を使い、指定した製品だけにスキルとサブエージェントをリンクする。Git の更新は行わず、切り替え先のレビュー担当は未設定の場合だけ自動設定する。

1. 切り替え先は Claude Code（`claude`）、Codex（`codex`）、Antigravity（`antigravity`）のいずれか。指定がなければ現在の製品を除いた 2 つを提示し、回答を待つ。同じ製品なら変更せず、その旨を伝える。
2. 委任・レビュー・一括整備が進行中なら切り替えを見送り、終了後に再実行するよう伝える。
3. `<切り替え先>` に選んだ値を 1 つだけ渡す。失敗時は原因と反映済みの変更を伝え、管理外のファイルを上書きしない。
4. リンク・専用 CLI の変更と、導入確認で見つかった不足や警告を区別して報告する。切り替え後は移行先で新しいチャットを開くよう案内する。

## Claude Code での実行

```bash
bash "${CLAUDE_SKILL_DIR}/scripts/switch.sh" <切り替え先>
```
