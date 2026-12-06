## Codex での実行

短い出力で成否が分かる確認は Root が行い、テスト全体・複数検査・長い CI ログの切り分けを Luna に任せる。前後比較には専用 CLI `agent-skills changes` を使う。

```bash
agent-skills changes snap [--cd <dir>]
```

`luna-checker` を選ぶ。専用 agent を使えない場合の代行委任は `{{agent_model:luna-checker}}` と `{{agent_effort:luna-checker}}` の両方が指定可能なときだけ行う。コマンドごとのログと終了コードを残すよう依頼する。

```bash
agent-skills changes check <実行フォルダ>
```

失敗した確認だけを同じ委任先に再実行する場合は、先に `snap` で現在の状態を取り直してから再度 `check` する。

```bash
agent-skills changes snap <実行フォルダ>
```
