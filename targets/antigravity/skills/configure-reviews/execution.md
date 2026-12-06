## Antigravity での実行

専用 CLI `agent-skills` を使って実行する。

```bash
agent-skills configure-reviews show
agent-skills configure-reviews auto
agent-skills configure-reviews probe --effort <現在のRootの推論レベル> [--root-model <Rootのモデル名>]
agent-skills configure-reviews save --team <担当名...>
agent-skills configure-reviews save --plan <設計担当名...> --diff <差分担当名...>
agent-skills configure-reviews reset
```

Gemini 以外が Root の場合は `probe` に `--root-model <Rootのモデル名>` も渡す。
