---
name: check-skills
description: "Codex 用スキルの定義・設定・リンクと実行環境を確認し、使える範囲と不足への対処を示す。"
---

# スキルを使う準備を確認する

確認対象のスキル定義、設定、リンク、参照する補助ファイル、必要なコマンド・バージョン・認証を調べる。本処理そのものは起動しない。

1. 対象エージェントの確認スクリプトを実行し、スキルの宣言と参照先を照合する。
2. 利用可能なコマンド、モデル・サブエージェント、ログイン状態、必要な権限を確認する。秘密値は表示しない。
3. スキルごとに「使える・条件付き・使えない・未確認」を根拠とともに示し、不足の影響と対処を案内する。ログイン不足と権限不足は区別する。

## Codex での実行

`agent-skills check-skills codex` を実行する。

```bash
agent-skills check-skills codex
```

`agent-skills` が `PATH` で解決できない、または起動に失敗する場合（未配置・`~/.zshenv` 未設定・破損時）は、このスキルのディレクトリを基準に次をサンドボックス外（ホスト）で実行して状態と対処を確認する。

```bash
bash scripts/check.sh
```

`SKILL.md` と `agents/openai.yaml` の名前・形式・implicit/manual 設定、参照ファイル、専用 CLI (`agent-skills`) の配置・`PATH`・世代状態を照合する。指定プロジェクトや改名先があればそのパスで構成と権限も確かめる（「このプロジェクト」は現在の作業場所とし、指定がないときのプロジェクト固有条件は未確認とする）。Luna・Astra・Sol・Terra の各 agent の名前・モデル・effort、保存済みのレビュー担当と外部 CLI 診断を報告する。モデルの実応答を確かめる場合は `$configure-reviews`、リンク不足は `scripts/link-skills.sh --codex` を案内する。

以下はネットワーク・認証・ホーム配下の設定・Git 一時領域へのアクセスが必要なため、サンドボックス外（ホスト）で実行する: `agent-skills check-skills codex`
