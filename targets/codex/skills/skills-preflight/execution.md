## Codex 固有の読み取り専用確認

```bash
bash <スキルの実体>/scripts/check.sh
```

`SKILL.md` と `agents/openai.yaml` の名前・形式・implicit/manual 設定、参照ファイルを照合する。指定プロジェクトや改名先があればそのパスで構成と権限も確かめる。「このプロジェクト」は現在の作業場所とし、指定がないときのプロジェクト固有条件は未確認とする。Luna agent の名前・モデル・effort、Codex CLI のログイン状態とレビュー担当モデルの可用性を確認し、本体 workflow は実行しない。リンクが不足していれば agent-skills main checkout から `scripts/link-skills.sh --codex` を案内する。
