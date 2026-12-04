## Claude Code の実行方法

要件が決まっていても、小さく簡単に確認できる修正はClaudeが直接行う。委任はメインが auto モードで動作していると確認できる場合に限る。Haiku はメインと同じ権限モードを使う。`haiku-implementer` 定義と、worktree 境界を検査する hook が利用できることを `prepare.sh` が確認する。


1. タスクごとに実行フォルダを作る。

   ```bash
   bash "${CLAUDE_SKILL_DIR}/scripts/new-run.sh" <slug>
   ```

   出力された指示書に要件、完了条件、担当ファイル、参考箇所、確認方法を書く。秘密情報は渡さない。文書は残す事実やリンクで確かめる。テストの整理では検出する不具合と観測点を保ち、lint の修正では assertion の対象と期待値を保つ。DB や Docker を使う確認は、`${CLAUDE_SKILL_DIR}/references/checks.md` を読み、専用 worktree とロックを使える範囲だけ依頼する。指示書を書いたら準備する。

   ```bash
   bash "${CLAUDE_SKILL_DIR}/scripts/prepare.sh" [--cd <dir>] <実行フォルダ>
   ```

2. Agent の `subagent_type: haiku-implementer` を指定し、`model` と `effort` は省いて定義の Haiku 5.5 / max を使う。実行フォルダの `prompt.md` と `worktree` の絶対パスを渡す。並行に任せる場合は担当を一言伝え、同じメッセージで起動する。依存フォルダはリンクで共有されるため、インストールや更新は任せない。待つ間は依存しない作業を進める。

3. 完了したら差分と、hook が止めた操作の影響を確認する。

   ```bash
   bash "${CLAUDE_SKILL_DIR}/scripts/diff.sh" <実行フォルダ>
   ```

   要件・担当範囲・既存の挙動と照合できた変更だけを反映する。差し戻し・中断・競合の場合は worktree を残し、`${CLAUDE_SKILL_DIR}/references/recovery.md` を使う。

   ```bash
   bash "${CLAUDE_SKILL_DIR}/scripts/apply.sh" <実行フォルダ>...
   ```

4. 統合後の変更を確認する（担当は delegate-verification の基準）。必要な設計適合・画面確認の後、ユーザーが省くよう頼んだ場合を除き、統合した差分を implementation-review で確認する。レビュアー全員が結果を返さなければ未レビューと明記し、完了を保留する。担当、差分、確認結果は要点と保存先だけ報告する。
