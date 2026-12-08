---
name: delegate-implementation
description: "要件・変更範囲・確認方法が決まった実装や文書編集を、delegate-implementer サブエージェントに任せる。独立した変更は worktree ごとに並行して進める。"
---

# 実装を委任する

要件、担当範囲、完了条件、確認方法が決まったコードや文書の編集に使う。設計の選択や原因調査、認証・認可・課金・公開範囲に関する重要な判断、小さく簡単に確認できる修正は、製品別の実行章で別の方針が定められていなければメインが担当する。委任先や隔離した作業場所を用意できないとき、または委任を省くよう求められたときもメインが実装する。

1. 変更対象と契約が重ならず、互いの結果を待たずに確かめられる仕事だけを並行にする。依存する変更は先行分を取り込んでから始める。並行作業時や担当ファイルに既存の未コミット変更がある場合は独立した Git worktree で隔離し、単発・非並行かつ担当ファイルが clean な場合は worktree を作らず対象リポジトリを直接編集してもよい。
2. 各作業に要件、完了条件、担当ファイル、参考箇所、確認方法を渡す。秘密情報は含めない。文書は残す事実やリンクで確かめ、テストの整理では検出する不具合と観測点を保つ。
3. 終了後に差分と、制約で止められた操作の影響を調べ、要件・担当範囲・既存の挙動に合う変更だけを統合する（worktree を使わない直接編集では、対象リポジトリで担当パスの `git diff` に加え、リポジトリ全体の `git status --short --untracked-files=all` で未追跡ファイルや担当外への意図しない変更が増えていないことも確認する）。中断・差し戻し・競合時は [委任が止まったとき・差分を反映できないとき](references/recovery.md) に従う。
4. 統合後、担当範囲と完了条件に沿って変更を確認し、実行できなかった項目は未確認として記録する（ただし worktree を使わない単発・非並行の直接編集において、委任先の最後の編集後に予定コマンドを実行した終了コード 0・ログ保存先・結果行をメインが確認でき、その後メインも追加編集しておらず設定・依存・共有サービス・実行条件が同一の場合は、統合後の同一テスト再実行を省略できる）。必要な画面確認の後、ユーザーが省くよう頼んだ場合を除き統合差分を `review-changes` で確認する。予定したレビュアー全員の結果が揃わなければ未レビューと明記し、完了を保留する。

## Antigravity での実行

委任対象の実装と指定されたテストは、`delegate-implementer` サブエージェントで行う（小さく簡単に確認できる修正は共通方針どおり Root が直接行う）。次のいずれかに当たる場合は委任せず親エージェントが直接実装する。

- 現在のワークスペース自体が対象 Git リポジトリのトップレベルでない場合（非 Git ディレクトリ、入れ子リポジトリ、ワークスペース外の `--cd <dir>` 等）
- 担当パス自体に親の未コミット変更・未追跡ファイルがある場合（既存の隔離 worktree が残っていれば `send_message` で継続できる）
- 専用定義 `delegate-implementer` を利用できない場合

1. ワークスペースモードを選んで `invoke_subagent` で `TypeName: "delegate-implementer"` を起動する（定義の `pro` を使うため `Model` 引数は省略する）。要件、完了条件、担当ファイル（リポジトリルート相対パス）、参考箇所、確認方法を渡し、ファイルの移動・削除は `git mv`/`git rm` ではなく通常操作（`mv`/`rm` 等）で行うよう伝える。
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
