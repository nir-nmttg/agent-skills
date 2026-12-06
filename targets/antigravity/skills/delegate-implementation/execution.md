## Antigravity での実行

委任対象の実装と指定されたテストは、Antigravity 標準の隔離 worktree（`Workspace: "branch"`）と `delegate-implementer` サブエージェントで行う（小さく簡単に確認できる修正は共通方針どおり Root が直接行う）。次のいずれかに当たる場合は委任せず親エージェントが直接実装する。

- 現在のワークスペース自体が対象 Git リポジトリのトップレベルでない場合（非 Git ディレクトリ、入れ子リポジトリ、ワークスペース外の `--cd <dir>` 等）
- 担当パスまたは参照・テスト対象に親の未コミット変更・未追跡ファイルがある場合（コミット前の先行委任結果に依存する後続変更を含む。ただし既存の隔離 worktree が残っていれば `send_message` で継続できる）
- 専用定義 `delegate-implementer` を利用できない場合

1. `invoke_subagent` で `TypeName: "delegate-implementer"`・`Workspace: "branch"` を指定し（定義の `{{agent_model:delegate-implementer}}` を使うため `Model` 引数は省略する）、要件、完了条件、担当ファイル（リポジトリルート相対パス）、参考箇所、確認方法を渡す。ファイルの移動・削除は `git mv`/`git rm` ではなく通常操作（`mv`/`rm` 等）で行うよう伝える。並行に任せる場合は同じターンで複数起動する。

2. 完了後、`invoke_subagent` が返した隔離 worktree パス（`workspaceUris`）に対し、親エージェントが差分と新規ファイルを確認する。差し戻しは `send_message` で同じサブエージェントへ送り、同じ隔離 worktree で修正させる。

   ```bash
   git --no-optional-locks -C <隔離worktree> status --short --untracked-files=all
   git --no-optional-locks -C <隔離worktree> --literal-pathspecs diff --binary --no-ext-diff --no-textconv --src-prefix=a/ --dst-prefix=b/
   ```

3. 採用する変更だけを親リポジトリのトップレベルへ統合する（親の担当外パスに未コミット変更がある場合も含め、担当パスだけを明示して反映する）。新規ファイルがある場合は `git -C <隔離worktree> add -N -- <新規ファイル>` のうえで、次の形式で差分を取り込んで確認する。途中失敗・競合時は [委任が止まったとき・差分を反映できないとき](references/recovery.md) の判断基準に従い（`<worktree コマンド> diff` は上記の `git -C <隔離worktree>` 確認に読み替える）、差し戻すか破棄するかを決める。

   ```bash
   git --no-optional-locks -C <隔離worktree> --literal-pathspecs diff --binary --no-ext-diff --no-textconv --src-prefix=a/ --dst-prefix=b/ -- <担当パス...> > /tmp/delegate.patch
   git -c apply.ignoreWhitespace=no apply --binary --check /tmp/delegate.patch
   git -c apply.ignoreWhitespace=no apply --binary /tmp/delegate.patch
   ```

4. 必要な変更をすべて親へ統合・確認できたか、変更を採用せず破棄すると決めた場合のみ、`manage_subagents`（`Action: "kill"`）でサブエージェントを終了して隔離 worktree を片づける（`kill` すると隔離 worktree が削除されるため、回収・統合完了または破棄決定前に終了しない）。
