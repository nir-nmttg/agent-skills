## Codex での実行

短い出力で成否が分かる確認は Root が行い、テスト全体・複数検査・長い CI ログの切り分けを Luna に任せる。

`luna-checker` を選ぶ。専用 agent を使えない場合の代行委任は `{{agent_model:luna-checker}}` と `{{agent_effort:luna-checker}}` の両方が指定可能なときだけ行う。ログ保存先ディレクトリを伝え、コマンドごとのログ（`cmd-<番号>.log`）と終了コードを残すよう依頼する。意図しない変更の有無を確かめたい場合は、実行前後に `git status --short`（または `git diff | shasum`）で比較する。
