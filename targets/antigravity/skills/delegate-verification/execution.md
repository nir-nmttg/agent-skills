## Antigravity での実行

短い出力で成否が分かる確認は Root が行い、テスト全体・複数検査・長い CI ログの切り分けを `delegate-checker` サブエージェントに任せる。前後比較には専用 CLI `agent-skills changes` を使う。対象ディレクトリ（`--cd <dir>` 等）が現在のワークスペース外を指す場合や専用定義を利用できない場合は委任せず親エージェントが直接確認する。

1. 実行前の作業ツリーとステージを記録する。

   ```bash
   agent-skills changes snap [--cd <dir>]
   ```

2. `invoke_subagent` で `TypeName: "delegate-checker"`・`Workspace: "inherit"` を指定し（定義の `{{agent_model:delegate-checker}}` を使うため `Model` 引数は省略する）、作業場所の絶対パス、サンドボックス内で書き込み可能な `/tmp` 配下の一意なログ保存先（例: `/tmp/agent-skills-verify-<run-id>`）、コマンドと確認条件を渡す。CI ログの切り分けでは、親エージェントがホスト側で `gh` を使って `/tmp` 配下へ保存したログファイルを `delegate-checker` に渡して解析させる（サンドボックス内では外部通信・`gh` 認証を使えない）。

3. 終了後に状態を比較する。失敗項目だけ同じサブエージェントへ `send_message` で再実行する場合は、先に `snap` で現在の状態を取り直してから再度 `check` する。

   ```bash
   agent-skills changes check <実行フォルダ>
   agent-skills changes snap <実行フォルダ>
   ```
