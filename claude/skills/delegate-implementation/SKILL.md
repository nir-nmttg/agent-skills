---
name: delegate-implementation
description: 要件・担当範囲・確認方法が決まった実装や文書編集を、auto モードで Haiku 5.5 に任せる。独立した変更は worktree ごとに並行して進める。
argument-hint: "[--cd <リポジトリ>] <実装してほしいこと>"
allowed-tools: Bash(bash *delegate-implementation/scripts/new-run.sh*), Bash(bash *delegate-implementation/scripts/prepare.sh*), Bash(bash *delegate-implementation/scripts/diff.sh*), Bash(bash *delegate-implementation/scripts/apply.sh*), Read, Grep, Glob, Write(//**/artifacts/delegate-implementation/claude/**), Edit(//**/artifacts/delegate-implementation/claude/**), Write(//**/artifacts/haiku-implementation/**), Edit(//**/artifacts/haiku-implementation/**)
---

# Haiku 5.5 に実装を任せる

引数: $ARGUMENTS

## 委任の条件

**メインが auto モードと確認できる場合にだけ委任する。** Haiku はメインと同じ権限モードで動く。auto 以外や不明の場合は Claude が実装する。委任には専用の `haiku-implementer` と worktree の境界を守る hook が必要で、準備スクリプトがリンクを確かめる。

要件・変更範囲・確認方法が決まった実装や文書編集を任せる。設計判断、原因調査、認証・認可・課金・公開範囲などの重要な判断、Claude が早く確実にできる修正はメインで扱う。ユーザーが委任を省くよう頼んだ場合も同様。

## 手順

1. ファイルと契約が重ならず、互いの結果なしで検証できる部分を並行に進める。依存する変更は前の結果を反映してから次の worktree を作る。

2. タスクごとに実行フォルダを作る。

   ```bash
   bash "${CLAUDE_SKILL_DIR}/scripts/new-run.sh" <slug>
   ```

   出力された指示書に要件、完了条件、担当ファイル、参考箇所、確認方法を書く。秘密情報は渡さない。文書は残す事実やリンクで確かめる。テストの整理では検出する不具合と観測点を保ち、lint の修正では assertion の対象と期待値を保つ。DB や Docker を使う確認は、`${CLAUDE_SKILL_DIR}/references/checks.md` を読み、専用 worktree とロックを使える範囲だけ依頼する。指示書を書いたら準備する。

   ```bash
   bash "${CLAUDE_SKILL_DIR}/scripts/prepare.sh" [--cd <dir>] <実行フォルダ>
   ```

3. Agent の `subagent_type: haiku-implementer` を指定し、`model` と `effort` は省いて定義の Haiku 5.5 / max を使う。実行フォルダの `prompt.md` と `worktree` の絶対パスを渡す。並行に任せる場合は担当を一言伝え、同じメッセージで起動する。依存フォルダはリンクで共有されるため、インストールや更新は任せない。待つ間は依存しない作業を進める。

4. 完了したら差分と、hook が止めた操作の影響を確認する。

   ```bash
   bash "${CLAUDE_SKILL_DIR}/scripts/diff.sh" <実行フォルダ>
   ```

   要件・担当範囲・既存の挙動と照合できた変更だけを反映する。差し戻し・中断・競合の場合は worktree を残し、`${CLAUDE_SKILL_DIR}/references/recovery.md` を使う。

   ```bash
   bash "${CLAUDE_SKILL_DIR}/scripts/apply.sh" <実行フォルダ>...
   ```

5. 統合後の変更を確認する（担当は delegate-verification の基準）。必要な設計適合・画面確認の後、ユーザーが省くよう頼んだ場合を除き、統合した差分を implementation-review で確認する。レビュアー全員が結果を返さなければ未レビューと明記し、完了を保留する。担当、差分、確認結果は要点と保存先だけ報告する。
