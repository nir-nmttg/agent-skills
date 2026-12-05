## 担当の確認と保存

このスキルのディレクトリを基準に実行する。

```bash
python3 -I -S -B scripts/omni_review.py show codex
python3 -I -S -B scripts/probe.py codex
python3 -I -S -B scripts/omni_review.py save codex --plan <設計担当名...> --diff <差分担当名...>
python3 -I -S -B scripts/omni_review.py reset codex
```

接続確認は Root の推論レベルを自動取得する。別途現在の値が分かる場合は `--effort <level>` を指定できる。
