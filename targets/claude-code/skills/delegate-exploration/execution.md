## Claude Code の委任先

場所が分かっている短い確認や、設計・削除判断の根拠に直結するコードはClaudeが直接読む。

`Agent` ツールの `subagent_type` は `haiku-explorer` にする。定義の Haiku 5.5 / max を使うため `model` と `effort` は省く。`--cd <dir>` があればその絶対パスを対象リポジトリとして指定する。削除の根拠に「見つからなかった」を使う場合は Claude でも検索する。
