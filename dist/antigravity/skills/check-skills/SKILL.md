---
name: check-skills
description: "Antigravity の配布・リンク、設定済みレビュー担当と必要なローカル CLI 状態を確認し、未確認事項を報告する。"
disable-model-invocation: true
---

# スキルを使う準備を確認する

確認対象のスキル定義、設定、リンク、参照する補助ファイル、必要なコマンド・バージョン・認証を調べる。本処理そのものは起動しない。

1. 対象エージェントの確認スクリプトを実行し、スキルの宣言と参照先を照合する。
2. 利用可能なコマンド、モデル・サブエージェント、ログイン状態、必要な権限を確認する。秘密値は表示しない。
3. スキルごとに「使える・条件付き・使えない・未確認」を根拠とともに示し、不足の影響と対処を案内する。ログイン不足と権限不足は区別する。

## Antigravity での実行

`agent-skills check-skills` を実行する。

```bash
agent-skills check-skills
```

`agent-skills` が `PATH` で解決できない場合だけ、このスキルのディレクトリを基準に次をサンドボックス外（ホスト）で実行して状態と対処を確認する（`agent-skills` が見つかった後の失敗は原因を報告する）。

```bash
python3 -I -S -B scripts/check_skills.py
```

`agy -p /skills --output-format json` が報告する実際の採用元と `model_invocable`、設定済みの global skills・agents・rules リンク、専用 CLI (`agent-skills`) の配置・`PATH`・設定（`cli.json` の導入製品）、保存済みのレビュー担当一覧と必要なローカル CLI・認証状態を確認する。モデルやレビューは起動しないため、モデルの実行権限と課金を伴う本体 workflow は未確認と報告する。同名の skill が別の場所から採用されている場合は競合として示し、不足への対処コマンドを案内する。

以下はネットワーク・認証・ホーム配下の設定・Git 一時領域へのアクセスが必要なため、サンドボックス外（ホスト）で実行する: `agent-skills check-skills`
