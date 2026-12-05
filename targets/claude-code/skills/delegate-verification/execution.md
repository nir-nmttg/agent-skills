## Claude Code での実行

短い出力で成否が分かる確認や結果自体を読む確認は Claude が行い、テスト全体・複数検査・長い CI ログの切り分けを Haiku に任せる。ユーザーが Claude に直接実行を指定した確認は Claude が行う。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/changes.py" prepare --product claude-code [--cd <dir>]
```

Agent の `subagent_type` に `haiku-checker` を指定し、`model` と `effort` は渡さない。作業場所の絶対パスとログ保存先（`prepare` が返した実行フォルダ）を渡す。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/changes.py" check <実行フォルダ>
```

失敗した確認だけを同じ委任先に再実行する場合は、先に `snap` で現在の状態を取り直してから再度 `check` する。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/changes.py" snap <実行フォルダ>
```
