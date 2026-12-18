## Codex での実行

専用 CLI `agent-skills` を使って実行する。

```bash
agent-skills configure-reviews --product codex show
agent-skills configure-reviews --product codex auto
agent-skills configure-reviews --product codex probe
agent-skills configure-reviews --product codex save --plan <設計担当名...> --changes <実装担当名...>
agent-skills configure-reviews --product codex reset
```

接続確認の推論レベルは Root から自動取得する。別途現在の値が分かる場合は `--effort <level>` を指定できる。

`needs_agent` の担当は Codex のサブエージェントで確認する。担当に対応するサブエージェント（`astra-reviewer`）を指定し、`reasoning_effort` は Root に合わせる。入力はこのスキルの `assets/probe.md` の絶対パスだけとし、そのファイルだけを読んで回答するよう伝える。`OMNI_REVIEW_OK` と応答した担当を利用可能とする。
