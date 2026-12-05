---
name: omni-review-config
description: "利用できるレビュー担当を実際に確認し、今後使う設計用・差分用の組み合わせを製品ごとに保存・変更・解除する。"
disable-model-invocation: true
allowed-tools: "Bash(python3 -I -S -B *omni-review-config/scripts/omni_review.py*), Bash(python3 -I -S -B *omni-review-config/scripts/probe.py*)"
---

# レビュー担当を設定する

起動元の製品に、設計用と差分用（実装・設計適合）の担当を保存する。設定は別のリポジトリや新しいチャットにも適用される。

- 現在の組み合わせを尋ねられたら `show`、単体に戻す依頼なら `reset` の結果を伝える。
- 初回設定・変更では `show` で現在値を確認し、`probe.py` で候補に接続する。`phases` と応答結果を示し、新しく加える担当は応答を確認できた候補から選び、設計用・差分用を各1人以上にする。保存済みの担当が一時的に応答しない場合は、維持する選択肢も示す。
- 選択が決まったら `save` で両方を保存する。設定を読み込めない場合は、診断に沿って再設定または解除を案内する。

## 担当の確認と保存


```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/omni_review.py" show claude-code
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/probe.py" claude-code --effort <現在のRootの推論レベル>
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/omni_review.py" save claude-code --plan <設計担当名...> --diff <差分担当名...>
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/omni_review.py" reset claude-code
```

`needs_agent` の担当は Agent ツールで確認する。担当に対応する `subagent_type: fable-reviewer` または `opus-reviewer` を指定し、`model` 引数は渡さず、`effort` は親に合わせる（空・`auto` は `high`）。入力は `${CLAUDE_SKILL_DIR}/assets/probe.md` の絶対パスだけとし、そのファイルだけを読んで回答するよう伝える。`OMNI_REVIEW_OK` と応答した担当を利用可能とする。
