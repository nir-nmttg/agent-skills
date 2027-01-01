---
name: configure-reviews
description: "ログイン済み CLI の自動設定や応答確認をもとに、実装レビューの担当を製品ごとに保存・変更・単体復帰する。"
disable-model-invocation: true
metadata:
  "opencode/autoinvoke": false
---

# レビュー担当を設定する

起動元の製品の実装レビュー担当を設定する。設定は別のリポジトリや新しいチャットにも適用される。導入・更新時は設定ファイルがない製品だけ初期設定を作成する。

- **現在の設定確認**は `show` の結果を伝える。
- **自動設定・再検出**は `auto` を実行する（実推論の応答確認は行わず、ログイン確認済みの外部担当を選び、判定不能な外部担当は既存有効設定を維持して注記する。既定担当の扱いは製品別の実行章で上書きがない限り自製品既定を常に含む）。
- **単体復帰**は `reset` を実行して結果を伝える。
- **実応答を確認して個別に選ぶ場合**は、`show` で現在値を確認（読み込みエラー時は診断を伝えたまま次へ進む）し、`probe` で接続確認する（`needs_agent` の担当は製品ごとのサブエージェント手順で `OMNI_REVIEW_OK` を確認する）。
  - 確認結果は次の 4 区分で提示する。
    - **すぐ選べる担当**（`completed`、またはサブエージェントで `OMNI_REVIEW_OK` 確認済み）
    - **ログインすれば追加できる担当**（`needs_login`：`login_command` を案内する）
    - **未導入・非対応の担当**（`unavailable`：CLI 未導入またはモデル非対応）
    - **実行エラーの担当**（`failed`：理由を添える）
  - ログインは強制せず自動実行もしない。追加希望時はユーザーにログイン完了してもらってから `probe` または `auto` を再実行する。
  - 新規追加は応答確認済みの候補から選び、保存済み担当が一時不応答なら維持案も示す。
  - 維持する担当も含めて `astra`・`opus`・`neon` から 1 体以上（製品別の実行章で単独担当の指定がある場合はそれを含む）を `save --changes <実装担当...>` で保存する。設定を読み込めない場合は診断に沿って `auto`・`save`・`reset` を案内する。

## OpenCode での実行

専用 CLI `agent-skills` を使って実行する。OpenCode 側の推論レベルやモデルに関わらず推論ティアは **`T3` 固定**（全員 `high`・既定タイムアウト 15 分）のため `--effort` は省略できる。

```bash
agent-skills configure-reviews --product opencode show
agent-skills configure-reviews --product opencode auto
agent-skills configure-reviews --product opencode probe [--root-model <Rootのモデル名>]
agent-skills configure-reviews --product opencode save --changes <実装担当名...>
agent-skills configure-reviews --product opencode reset
```

- `auto` はログイン済みの他社 CLI（`astra`・`opus`・`neon`）があれば外部担当のみを保存し、1 件もなければ単体既定の `root`（Root 同モデル継承の `followup-reviewer` 1 体）へフォールバックする。
- `probe` は外部候補 3 体（`astra`・`opus`・`neon`）の実応答を確認する（記録用に `--root-model <Rootのモデル名>` を任意指定可）。`save --changes` には外部担当の 1〜3 体か `root` 単独を指定でき、`root` と外部担当の混在はできない（`reset` でも単体既定の `root` に戻す）。
- `shell` ツールの実行が時間超過でバックグラウンドへ自動移行した場合は、完了通知を待ち、同じコマンドを再実行しない。

以下はネットワーク・認証・ホーム配下の設定・Git 一時領域へのアクセスが必要なため、サンドボックス外（ホスト）で実行する: `agent-skills configure-reviews`
