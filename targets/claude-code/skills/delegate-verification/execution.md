## Claude Code での実行

短い出力で成否が分かる確認や結果自体を読む確認は Claude が行い、テスト全体・複数検査・長い CI ログの切り分けを Haiku に任せる。ユーザーが Claude に直接実行を指定した確認は Claude が行う。

Agent の `subagent_type` に `haiku-checker` を指定し、`model` と `effort` は渡さない。作業場所の絶対パスとログ保存先、コマンドと確認条件を渡す。意図しない変更の有無を確かめたい場合は、実行前後に `git status --short`（または `git diff | shasum`）で比較する。
