## Codex での実行

`agent-skills update-skills codex` を実行する（メイン checkout の更新スクリプトを実行するため、常時許可には登録せず個別承認で実行する）。

```bash
agent-skills update-skills codex
```

`agent-skills` が `PATH` で解決できない、または起動に失敗する場合（未配置・`~/.zshenv` 未設定・破損時）は、このスキルのディレクトリを基準に次をサンドボックス外（ホスト）で実行する。

```bash
bash scripts/update.sh
```
