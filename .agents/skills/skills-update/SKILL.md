---
name: skills-update
description: agent-skills の既定ブランチを更新し、Codex のリンクと事前確認の結果を表示する。
---

# Codex のスキルを更新する

スキルの実体を基準に `../../../scripts/update-skills.sh` を `--codex` 付きで一度実行する。更新先はスキル集のメイン checkout とその既定ブランチ。対象プロジェクトのチェックアウトとは区別する。

```bash
bash <スキル集>/scripts/update-skills.sh --codex
```

現在のリモートの既定ブランチと、変更のない作業ツリーを確認できる場合に fast-forward する。更新中は同じ checkout で別の Git 操作を行わない。取り込みに失敗した場合はリンクも見送り、理由を伝える。ブランチの切り替え・退避・リセットによる修復は別の依頼として扱う。

変更前後のコミット、Codex 用リンクの変更、導入の確認結果を簡潔に報告する。コマンドや認証の不足があれば `$skills-preflight` の確認につなげる。
