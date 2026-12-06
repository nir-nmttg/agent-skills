## Codex での実行

`agent-skills check-skills` を実行する。

```bash
agent-skills check-skills
```

`agent-skills` が `PATH` で解決できない、または旧世代スナップショット等で起動に失敗する場合は、このスキルのディレクトリを基準に次をサンドボックス外（ホスト）で実行して状態と対処を確認する。

```bash
python3 -I -S -B scripts/check_skills.py
```

`SKILL.md` と `agents/openai.yaml` の名前・形式・implicit/manual 設定、参照ファイル、専用 CLI (`agent-skills`) の配置・`PATH`・世代状態を照合する。指定プロジェクトや改名先があればそのパスで構成と権限も確かめる（「このプロジェクト」は現在の作業場所とし、指定がないときのプロジェクト固有条件は未確認とする）。Luna・Astra の各 agent の名前・モデル・effort、保存済みのレビュー担当と外部 CLI 診断を報告する。モデルの実応答を確かめる場合は `$configure-reviews`、リンク不足は `scripts/link-skills.sh --codex` を案内する。
