## Antigravity での実行

`agent-skills update-skills --product antigravity` を実行する（メイン checkout の更新スクリプトを実行するため、常時許可には登録せず個別承認で実行する）。

```bash
agent-skills update-skills --product antigravity
```

`agent-skills` が `PATH` で解決できない場合だけ、このスキルのディレクトリを基準に次をサンドボックス外（ホスト）で実行する（`agent-skills` が見つかった後の失敗は原因を報告する）。

```bash
bash scripts/update.sh
```
