## Codex での実行

このスキルのディレクトリを基準に `scripts/check.sh` を実行する。

```bash
bash scripts/check.sh
```

`SKILL.md` と `agents/openai.yaml` の名前・形式・implicit/manual 設定、参照ファイルを照合する。指定プロジェクトや改名先があればそのパスで構成と権限も確かめる（「このプロジェクト」は現在の作業場所とし、指定がないときのプロジェクト固有条件は未確認とする）。Luna・Astra・Sol・Terra の各 agent の名前・モデル・effort、保存済みのレビュー担当と外部 CLI 診断を報告する。モデルの実応答を確かめる場合は `$omni-review-config`、リンク不足は `scripts/link-skills.sh --codex` を案内する。
