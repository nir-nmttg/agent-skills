---
name: delegate-codebase-exploration
description: "複数ファイルにまたがる定義・利用箇所・影響範囲の広い調査を委任し、結論と根拠を得る。"
argument-hint: "[--cd <リポジトリ>] <調べてほしいこと>"
allowed-tools: "Read, Grep, Glob"
---

# コードの調査を委任する

複数ファイルにまたがる定義・利用箇所・既存実装・影響範囲の調査を読み取り専用で任せる。場所が分かる短い確認や修正を伴うデバッグは Root が行う。

1. 秘密情報を除き、質問・対象・検索範囲・手がかりを渡す。独立した質問は並行して調べられる。
2. 結論・根拠の `path:line`・検索範囲・未確認点を受け取る。Root は設計・削除・直後の編集に関わるコードを直接読んで判断する。参照が見つからないことを根拠に削除する場合は、削除前に自分でも検索する。

## Claude Code での実行

Agent の `subagent_type` に `haiku-explorer` を指定する。定義の `claude-haiku-5-5` / `max` を使うため `model` と `effort` は省略する。`--cd <dir>` があれば絶対パスで渡す。
