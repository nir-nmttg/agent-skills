## Codex での実行

このスキルのディレクトリを基準に実行する。

```bash
python3 -I -S -B scripts/omni_review.py show codex
python3 -I -S -B scripts/probe.py codex
python3 -I -S -B scripts/omni_review.py save codex --plan <設計担当名...> --diff <差分担当名...>
python3 -I -S -B scripts/omni_review.py reset codex
```

接続確認の推論レベルは Root から自動取得する。別途現在の値が分かる場合は `--effort <level>` を指定できる。

`needs_agent` の担当は Codex のサブエージェントで確認する。担当に対応する `astra-reviewer`・`sol-reviewer`・`terra-reviewer` を指定し、`reasoning_effort` は Root に合わせる。入力はこのスキルの `assets/probe.md` の絶対パスだけとし、そのファイルだけを読んで回答するよう伝える。`OMNI_REVIEW_OK` と応答した担当を利用可能とする。
