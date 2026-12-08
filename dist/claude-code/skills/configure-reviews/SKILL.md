---
name: configure-reviews
description: "ログイン済み CLI の自動設定や応答確認をもとに、設計・実装用のレビュー担当を製品ごとに保存・変更・単体復帰する。"
disable-model-invocation: true
allowed-tools: "Bash(python3 -I -S -B *configure-reviews/scripts/omni_review.py*)"
---

# レビュー担当を設定する

起動元の製品に、設計用・実装用の担当（通常モデルの `Opus`・`Sol`・`Neon` から選択）を保存する。設定は別のリポジトリや新しいチャットにも適用される。導入・更新時（`link-skills.sh`）にはログイン済みの外部 CLI を自動検出して上書き設定される。なお、上位モデル（`fable`・`astra`・`carbon`）は恒常設定には保存できず、Root が上位モデルのセッションで `review-plan` を実行するときに各社の通常担当から自動切替される。

- **現在の組み合わせの確認**は `show` の結果を伝える。
- **ログイン済み CLI に合わせた自動設定・再検出**は `auto` を実行する（`claude auth status`・`codex login status`・`agy models` で高速に確認し、実推論による応答確認は行わない。自製品の既定担当は常に含まれ、判定不能な外部担当は既存設定が有効なら維持して注記する）。
- **自製品単体に戻す依頼**は `reset` の結果を伝える（次回の `link-skills.sh` / `update-skills.sh` 実行時にはログイン済み CLI に合わせて再設定される旨を添える）。
- **実応答を確認して細かく選ぶ場合（用途ごとに分ける・一部を外す等）**は、`show` で現在値を確認（読み込みエラー時は診断を伝えたまま次へ進む）し、接続確認コマンドで候補に接続する（`needs_agent` の担当は製品ごとの手順で応答確認する）。
  - 確認結果は `phases` とあわせて次の 4 区分に分けて提示する。
    - **すぐ選べる担当**（`completed`、またはサブエージェントで `OMNI_REVIEW_OK` を確認済み）
    - **ログインすれば追加できる担当**（`needs_login`：`login_command` を案内する。Claude Code CLI は `claude auth login`、Codex CLI は `codex login`、Antigravity CLI は `agy` 起動によるログインとネットワーク確認）
    - **未導入・非対応の担当**（`unavailable`：CLI 未導入またはモデル非対応）
    - **実行エラーの担当**（`failed`：理由を添える）
  - ログインは強制せず、エージェントからログインコマンドを自動実行しない。ユーザーがログインして追加したい場合は、ユーザーにログインを完了してもらってから接続確認コマンドまたは `auto` を再実行する。
  - 手動選択で新しく加える担当は応答を確認できた候補から選び、設計用・実装用を各 1 人以上にする。保存済みの担当が一時的に応答しない場合は、維持する選択肢も示す。
  - 選択が決まったら `save` で保存する（両区分共通なら `--team <担当...>`、分ける場合は `--plan <設計担当...> --changes <実装担当...>`。次回の `link-skills.sh` / `update-skills.sh` 実行時にはログイン済み CLI に合わせて上書き更新される旨を添える）。設定を読み込めない場合は、診断に沿って `auto`・`save` による再設定または `reset` を案内する。

## Claude Code での実行

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/omni_review.py" show --product claude-code
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/omni_review.py" auto --product claude-code
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/omni_review.py" probe --product claude-code --effort "${CLAUDE_EFFORT:-high}"
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/omni_review.py" save --product claude-code --team <担当名...>
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/omni_review.py" save --product claude-code --plan <設計担当名...> --changes <実装担当名...>
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/omni_review.py" reset --product claude-code
```

`needs_agent` の担当は Agent ツールで確認する。`subagent_type` に `opus-reviewer` を指定し、`model` 引数は渡さず、`effort` には `probe` の出力にある `effective_effort` を渡す。入力は `${CLAUDE_SKILL_DIR}/assets/probe.md` の絶対パスだけとし、そのファイルだけを読んで回答するよう伝える。`OMNI_REVIEW_OK` と応答した担当を利用可能とする。
