---
name: configure-reviews
description: "ログイン済み CLI の自動設定や応答確認をもとに、設計・実装用のレビュー担当を製品ごとに保存・変更・単体復帰する。"
---

# レビュー担当を設定する

起動元の製品に、設計用・実装用の担当（通常モデルの `Opus`・`Sol`・`Neon` から選択）を保存する。設定は別のリポジトリや新しいチャットにも適用され、上位モデル（`fable`・`astra`・`carbon`）は保存せず Root が上位モデルの `review-plan` 実行時に自動切替される。なお、設定は次回 `link-skills.sh` / `update-skills` 実行時にログイン済み CLI で上書き再設定される。

- **現在の設定確認**は `show` の結果を伝える。
- **自動設定・再検出**は `auto` を実行する（実推論の応答確認は行わず、自製品既定は常に含み、判定不能な外部担当は既存有効設定を維持して注記する）。
- **単体復帰**は `reset` を実行して結果を伝える。
- **実応答を確認して個別に選ぶ場合**は、`show` で現在値を確認（読み込みエラー時は診断を伝えたまま次へ進む）し、`probe` で接続確認する（`needs_agent` の担当は製品ごとのサブエージェント手順で `OMNI_REVIEW_OK` を確認する）。
  - 確認結果は `phases` とあわせて次の 4 区分で提示する。
    - **すぐ選べる担当**（`completed`、またはサブエージェントで `OMNI_REVIEW_OK` 確認済み）
    - **ログインすれば追加できる担当**（`needs_login`：`login_command` を案内する）
    - **未導入・非対応の担当**（`unavailable`：CLI 未導入またはモデル非対応）
    - **実行エラーの担当**（`failed`：理由を添える）
  - ログインは強制せず自動実行もしない。追加希望時はユーザーにログイン完了してもらってから `probe` または `auto` を再実行する。
  - 新規追加は応答確認済みの候補から選び（設計用・実装用とも各 1 人以上）、保存済み担当が一時不応答なら維持案も示す。
  - `save`（共通は `--team <担当...>`、分離は `--plan <設計担当...> --changes <実装担当...>`）で保存する。設定を読み込めない場合は診断に沿って `auto`・`save`・`reset` を案内する。

## Codex での実行

専用 CLI `agent-skills` を使って実行する。

```bash
agent-skills configure-reviews show
agent-skills configure-reviews auto
agent-skills configure-reviews probe
agent-skills configure-reviews save --team <担当名...>
agent-skills configure-reviews save --plan <設計担当名...> --changes <実装担当名...>
agent-skills configure-reviews reset
```

接続確認の推論レベルは Root から自動取得する。別途現在の値が分かる場合は `--effort <level>` を指定できる。

`needs_agent` の担当は Codex のサブエージェントで確認する。`sol-reviewer` を指定し、`reasoning_effort` は Root に合わせる。入力はこのスキルの `assets/probe.md` の絶対パスだけとし、そのファイルだけを読んで回答するよう伝える。`OMNI_REVIEW_OK` と応答した担当を利用可能とする。

以下はネットワーク・認証・ホーム配下の設定・Git 一時領域へのアクセスが必要なため、サンドボックス外（ホスト）で実行する: `agent-skills configure-reviews`
