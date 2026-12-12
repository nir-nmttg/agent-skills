---
name: delegate-implementation
description: "計画確定後や複数ファイル・並行可能な実装・文書編集で原則起動し、要件と確認方法が決まった変更を delegate-implementer サブエージェントへ委任する。"
---

# 実装を委任する

計画確定後（`review-plan` 通過後を含む）や複数ファイル・複数モジュールにまたがる編集、並行可能な実装など、要件・担当範囲・完了条件・確認方法が決まったコードや文書の編集は原則このスキルで委任する。小さく簡単に確認できる修正、調査と修正を往復するデバッグ、設計・認証・認可・課金・公開範囲の重要な判断は、製品別の実行章で別の方針が定められていなければメインが担当する。委任先や隔離した作業場所を用意できないとき、または委任を省くよう求められたときもメインが実装する。

1. 変更対象と契約が重ならず、互いの結果を待たずに確かめられる仕事だけを並行にする。依存する変更は先行分を取り込んでから始める。並行作業時や担当ファイルに既存の未コミット変更がある場合は独立した Git worktree で隔離し、単発・非並行かつ担当ファイルが clean な場合は worktree を作らず対象リポジトリを直接編集してもよい（製品別の実行章で追加条件がある場合はそれに従う）。
2. 各作業に要件、完了条件、担当ファイル、参考箇所、確認方法を渡す。秘密情報は含めない。文書は残す事実やリンクで確かめ、テストの整理では検出する不具合と観測点を保つ。
3. 終了後に差分と、制約で止められた操作の影響を調べ、要件・担当範囲・既存の挙動に合う変更だけを統合する（worktree を使わない直接編集では、対象リポジトリで担当パスの `git diff` に加え、リポジトリ全体の `git status --short --untracked-files=all` で未追跡ファイルや担当外への意図しない変更が増えていないことも確認する）。中断・差し戻し・競合時は [委任が止まったとき・差分を反映できないとき](references/recovery.md) に従う。
4. 統合後、担当範囲と完了条件に沿って変更を確認し、実行できなかった項目は未確認として記録する（単発の直接編集（非 worktree）で、委任先が最終編集後に実行した指定コマンドの終了コード 0・結果行をメインが確認でき、その後の作業ツリー・実行条件が変わっていない場合のみ統合後の再実行を省ける）。必要な画面確認の後、ユーザーが省くよう頼んだ場合を除き統合差分を `review-changes` で確認する。予定したレビュアー全員の結果が揃わなければ未レビューと明記し、完了を保留する。

## Antigravity での実行

委任対象の実装と指定されたテストは、`delegate-implementer` サブエージェントで行う（小さく簡単に確認できる修正は共通方針どおり Root が直接行う）。次のいずれかに当たる場合は委任せず親エージェントが直接実装する。

- 現在のワークスペース自体が対象 Git リポジトリのトップレベルでない場合（非 Git ディレクトリ、入れ子リポジトリ、ワークスペース外の `--cd <dir>` 等）
- 担当パス自体に親の未コミット変更・未追跡ファイルがある場合（既存の隔離 worktree が残っていれば `send_message` で継続できる）
- 専用定義 `delegate-implementer` を利用できない場合

1. ワークスペースモードを選んで `invoke_subagent` で `TypeName: "delegate-implementer"` を起動する（定義の `pro` を使うため `Model` 引数は省略する）。要件、完了条件、担当ファイル（リポジトリルート相対パス）、参考箇所、確認方法を渡す。
   - **作業ツリー全体が clean かつ単発・非並行**: `Workspace: "inherit"` で直接編集する。
   - **並行作業時、または担当外パスに親の未コミット変更・未追跡ファイルがある場合**: `Workspace: "branch"` で隔離 worktree を作成する（並行時は同一ターンで複数起動）。

2. 完了後、モードに応じて差分と未追跡ファイルを確認する。差し戻しは `send_message` で同じサブエージェントへ送る。
   - **`Workspace: "inherit"`**: 親リポジトリで `git --no-optional-locks status --short --untracked-files=all` と `git --no-optional-locks diff` で担当外への意図しない変更・未追跡ファイルがないことを確かめる。
   - **`Workspace: "branch"`**: 返却された隔離 worktree パス（`workspaceUris`）の `HEAD` 基準差分と未追跡ファイルを確認する。

   ```bash
   git --no-optional-locks -C <隔離worktree> status --short --untracked-files=all
   git --no-optional-locks -C <隔離worktree> --literal-pathspecs diff --binary --no-ext-diff --no-textconv --src-prefix=a/ --dst-prefix=b/ HEAD
   ```

3. `Workspace: "branch"` のみ、採用変更だけを親トップレベルへ統合する。未追跡の新規ファイルがあれば先に `git --no-optional-locks -C <隔離worktree> add -N -- <新規ファイル...>` し、一時パッチ経由で検査・適用する。途中失敗・競合時は隔離 worktree を残して [委任が止まったとき・差分を反映できないとき](references/recovery.md) に従う（`diff` / `diff.patch` は上記の `git -C <隔離worktree>` 差分確認、`apply` は下記、`cleanup` は下の `manage_subagents` に読み替える）。

   ```bash
   patch=$(mktemp "${TMPDIR:-/tmp}/delegate-impl.XXXXXX") && trap 'rm -f "$patch"' EXIT &&
   git --no-optional-locks -C <隔離worktree> --literal-pathspecs diff --binary --no-ext-diff --no-textconv --src-prefix=a/ --dst-prefix=b/ HEAD -- <担当パス...> > "$patch" &&
   git -c apply.ignoreWhitespace=no apply --binary --check "$patch" &&
   git -c apply.ignoreWhitespace=no apply --binary "$patch"
   ```

4. `Workspace: "branch"` の隔離 worktree は、必要な変更をすべて親へ統合・確認できたか、変更を採用せず破棄すると決めた場合のみ `manage_subagents`（`Action: "kill"`）で片づける（`kill` で worktree が削除されるため、完了または破棄決定前に終了しない）。
