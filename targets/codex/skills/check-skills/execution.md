## Codex での実行

`agent-skills check-skills --product codex` を実行する。

```bash
agent-skills check-skills --product codex
```

`agent-skills` が `PATH` で解決できない場合だけ、このスキルのディレクトリを基準に次をサンドボックス外（ホスト）で実行して状態と対処を確認する（`agent-skills` が見つかった後の失敗は原因を報告する）。

```bash
python3 -I -S -B scripts/check_skills.py
```

配布物のファイル整合、Python・Git の環境、スキルのリンク状態、サブエージェントの管理コピーの配置・更新状態、共有ディレクトリ（`~/.agents/skills/`）との衝突、専用 CLI (`agent-skills`) の配置・`PATH`・設定（`cli.json` の導入済み CLI 製品）、保存済みのレビュー担当と外部 CLI 診断を確認・報告する。指定プロジェクトや改名先があればそのパスで構成と権限も確かめる（「このプロジェクト」は現在の作業場所とし、指定がないときのプロジェクト固有条件は未確認とする）。モデルの実応答を確かめる場合は `$configure-reviews`、リンク不足や管理コピーの未更新は `scripts/link-skills.sh --codex`（手動編集したファイルは保持される）を案内する。
