## Antigravity での実行

委任対象の実装と指定されたテストは、`delegate-implementer` サブエージェントで行う（小さく簡単に確認できる修正は共通方針どおり Root が直接行う）。次のいずれかに当たる場合は委任せず親エージェントが直接実装する。

- 現在のワークスペース自体が対象 Git リポジトリのトップレベルでない場合（非 Git ディレクトリ、入れ子リポジトリ、ワークスペース外の `--cd <dir>` 等）
- 担当パス自体に親の未コミット変更・未追跡ファイルがある場合（既存の隔離 worktree が残っていれば `send_message` で継続できる）
- 専用定義 `delegate-implementer` を利用できない場合

1. ワークスペースモードを選んで `invoke_subagent` で `TypeName: "delegate-implementer"` を起動する（定義の `{{agent_model:delegate-implementer}}` を使うため `Model` 引数は省略する）。要件、完了条件、担当ファイル（リポジトリルート相対パス）、参考箇所、確認方法を渡し、ファイルの移動・削除は `git mv`/`git rm` ではなく通常操作（`mv`/`rm` 等）で行うよう伝える。
   - **作業ツリー全体が clean かつ単発・非並行**: `Workspace: "inherit"` で対象リポジトリを直接編集する。
   - **並行作業時、または担当外パスに親の未コミット変更・未追跡ファイルがある場合**: `Workspace: "branch"` で隔離 worktree を作成する（並行に任せる場合は同じターンで複数起動する）。

2. 完了後、モードに応じて差分と未追跡ファイルを確認する。差し戻しは `send_message` で同じサブエージェントへ送る。
   - **`Workspace: "inherit"`（直接編集）**: 親リポジトリで `git --no-optional-locks status --short --untracked-files=all` と `git --no-optional-locks diff` を確認し、担当外への意図しない変更や未追跡ファイルがないことを確かめる（パッチ適用・`kill` による worktree 回収は不要）。
   - **`Workspace: "branch"`（隔離 worktree）**: `invoke_subagent` が返した隔離 worktree パス（`workspaceUris`）に対し、`HEAD` 基準の差分と未追跡ファイルを確認する。

   ```bash
   git --no-optional-locks -C <隔離worktree> status --short --untracked-files=all
   git --no-optional-locks -C <隔離worktree> --literal-pathspecs diff --binary --no-ext-diff --no-textconv --src-prefix=a/ --dst-prefix=b/ HEAD
   ```

3. `Workspace: "branch"` の場合のみ、採用する変更だけを親リポジトリのトップレベルへ統合する（親の担当外パスに未コミット変更がある場合も含め、担当パスだけを明示して反映する）。未追跡の新規ファイルがある場合のみ先に `git --no-optional-locks -C <隔離worktree> add -N -- <新規ファイル...>` を行い、確認したのと同じ `HEAD` 基準の差分を固有の一時パッチ経由で検査・適用して後始末する。途中失敗・競合時は隔離 worktree を残したまま [委任が止まったとき・差分を反映できないとき](references/recovery.md) の判断基準に従い（`<worktree コマンド> diff` と保存済み `diff.patch` は上記の `git -C <隔離worktree>` による担当パス差分確認、`apply` は下記の一時パッチ検査・適用、`cleanup` / `cleanup --discard` は下の `manage_subagents` による終了に読み替える）、差し戻すか破棄するかを決める。

   ```bash
   patch=$(mktemp "${TMPDIR:-/tmp}/delegate-impl.XXXXXX") && trap 'rm -f "$patch"' EXIT &&
   git --no-optional-locks -C <隔離worktree> --literal-pathspecs diff --binary --no-ext-diff --no-textconv --src-prefix=a/ --dst-prefix=b/ HEAD -- <担当パス...> > "$patch" &&
   git -c apply.ignoreWhitespace=no apply --binary --check "$patch" &&
   git -c apply.ignoreWhitespace=no apply --binary "$patch"
   ```

4. `Workspace: "branch"` の隔離 worktree は、必要な変更をすべて親へ統合・確認できたか、変更を採用せず破棄すると決めた場合のみ、`manage_subagents`（`Action: "kill"`）でサブエージェントを終了して片づける（`kill` すると隔離 worktree が削除されるため、回収・統合完了または破棄決定前に終了しない）。
