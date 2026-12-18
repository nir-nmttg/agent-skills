## Antigravity での実行

専用 CLI `agent-skills` を使って実行する。

```bash
agent-skills configure-reviews --product antigravity show
agent-skills configure-reviews --product antigravity auto
agent-skills configure-reviews --product antigravity probe --effort <現在のRootの推論レベル> --root-model <Rootのモデル名>
agent-skills configure-reviews --product antigravity save --plan <設計担当名...> --changes <実装担当名...>
agent-skills configure-reviews --product antigravity reset
```

ティア変換と記録のため `probe` には `--root-model <Rootのモデル名>` も渡す（未指定時は 4 段階の Gemini 既定扱い）。
