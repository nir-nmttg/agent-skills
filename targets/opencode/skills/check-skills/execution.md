## OpenCode での実行

`agent-skills check-skills --product opencode` を実行する。

```bash
agent-skills check-skills --product opencode
```

`agent-skills` が `PATH` で解決できない場合だけ、このスキルのディレクトリを基準に次をサンドボックス外（ホスト）で実行して状態と対処を確認する（`agent-skills` が見つかった後の失敗は原因を報告する）。

```bash
python3 -I -S -B scripts/check_skills.py
```

Git・`opencode` CLI、設定済みの global skills・agents リンク（`${XDG_CONFIG_HOME:-~/.config}/opencode/{skills,agents}`）、`~/.agents/skills/` や `~/.claude/skills/` 互換パスとの衝突・露出、専用 CLI（`agent-skills`）の配置・`PATH`・設定（`cli.json` の導入済み CLI 製品）、外部委任 CLI（`claude`・`codex`）のログイン状態、および現在のレビュー担当（外部担当設定時は対応する CLI、`neon` 設定時は `agy` モデル一覧を含む）を確認する。モデルやレビューは起動しないため、モデルの実行権限と課金を伴う本体 workflow は未確認と報告する。同名の skill が別の場所から露出している場合は競合として示し、不足への対処コマンドを案内する。
