対象作業の Git working tree を作業場所に指定して、スキル実体に属する `scripts/git-pr-state.sh` を Bash で実行する。`scripts/...` は本スキルのディレクトリから解決し、Git 状態の対象はコマンドの作業場所（対象作業の checkout）にする。取得できない項目は未確認として扱う。
