---
name: omni-review-config
description: "利用できるレビュー担当を実際に確認し、今後使う設計用・差分用の組み合わせを製品ごとに保存・変更・解除する。"
---

# レビュー担当を設定する

起動元の製品に、設計用と差分用（実装・設計適合）の担当を保存する。設定は別のリポジトリや新しいチャットにも適用される。

- 現在の組み合わせを尋ねられたら `show`、単体に戻す依頼なら `reset` の結果を伝える。
- 初回設定・変更では `show` で現在値を確認し、`probe.py` で候補に接続する（`needs_agent` の担当は製品ごとの手順で応答確認する）。
- 確認結果は `phases` とあわせて次の 4 区分に分けて提示する。
  - **すぐ選べる担当**（`completed`、またはサブエージェントで `OMNI_REVIEW_OK` を確認済み）
  - **ログインすれば追加できる担当**（`needs_login`：`login_command` を案内する。Claude Code CLI は `claude auth login`、Codex CLI は `codex login`、Antigravity CLI は `agy` 起動によるログインとネットワーク確認）
  - **未導入・非対応の担当**（`unavailable`：CLI 未導入またはモデル非対応）
  - **実行エラーの担当**（`failed`：理由を添える）
- ログインは強制せず、エージェントからログインコマンドを自動実行しない。ユーザーがログインして追加したい場合は、ユーザーにログインを完了してもらってから `probe.py` を再実行し、応答確認できた担当を含めて選択する。
- 新しく加える担当は応答を確認できた候補から選び、設計用・差分用を各 1 人以上にする。保存済みの担当が一時的に応答しない場合は、維持する選択肢も示す。
- 選択が決まったら `save` で両方を保存する。設定を読み込めない場合は、診断に沿って再設定または解除を案内する。

## Codex での実行

このスキルのディレクトリを基準に実行する。

```bash
python3 -I -S -B scripts/omni_review.py show codex
python3 -I -S -B scripts/probe.py codex
python3 -I -S -B scripts/omni_review.py save codex --plan <設計担当名...> --diff <差分担当名...>
python3 -I -S -B scripts/omni_review.py reset codex
```

接続確認の推論レベルは Root から自動取得する。別途現在の値が分かる場合は `--effort <level>` を指定できる。

`needs_agent` の担当は Codex のサブエージェントで確認する。担当に対応する `astra-reviewer`・`sol-reviewer`・`terra-reviewer` を指定し、`reasoning_effort` は Root に合わせる。入力はこのスキルの `assets/probe.md` の絶対パスだけとし、そのファイルだけを読んで回答するよう伝える。`OMNI_REVIEW_OK` と応答した担当を利用可能とする。

以下はネットワーク・認証・ホーム配下の設定・Git 一時領域へのアクセスが必要なため、サンドボックス外（ホスト）で実行する: `scripts/omni_review.py`・`scripts/probe.py`
