---
name: delegate-implementation
description: "計画確定後や複数ファイル・並行可能な実装・文書編集で原則起動し、要件と確認方法が決まった変更を auto モードで Haiku 5.5 に任せる。独立した変更は worktree ごとに並行して進める。"
argument-hint: "[--cd <リポジトリ>] <実装してほしいこと>"
allowed-tools: "Bash(python3 -I -S -B *delegate-implementation/scripts/worktree.py*), Read, Grep, Glob, Write(//**/artifacts/delegate-implementation/claude-code/**), Edit(//**/artifacts/delegate-implementation/claude-code/**)"
---

# 実装を委任する

計画確定後（`review-plan` 通過後を含む）や複数ファイル・複数モジュールにまたがる編集、並行可能な実装など、要件・担当範囲・完了条件・確認方法が決まったコードや文書の編集は原則このスキルで委任する。小さく簡単に確認できる修正、調査と修正を往復するデバッグ、設計・認証・認可・課金・公開範囲の重要な判断は、製品別の実行章で別の方針が定められていなければメインが担当する。委任先や隔離した作業場所を用意できないとき、または委任を省くよう求められたときもメインが実装する。

1. 変更対象と契約が重ならず、互いの結果を待たずに確かめられる仕事だけを並行にする。依存する変更は先行分を取り込んでから始める。並行作業時や担当ファイルに既存の未コミット変更がある場合は独立した Git worktree で隔離し、単発・非並行かつ担当ファイルが clean な場合は worktree を作らず対象リポジトリを直接編集してもよい（製品別の実行章で追加条件がある場合はそれに従う）。
2. 各作業に要件、完了条件、担当ファイル、参考箇所、確認方法を渡す。秘密情報は含めない。文書は残す事実やリンクで確かめ、テストの整理では検出する不具合と観測点を保つ。
3. 終了後に差分と、制約で止められた操作の影響を調べ、要件・担当範囲・既存の挙動に合う変更だけを統合する（worktree を使わない直接編集では、対象リポジトリで担当パスの `git diff` に加え、リポジトリ全体の `git status --short --untracked-files=all` で未追跡ファイルや担当外への意図しない変更が増えていないことも確認する）。中断・差し戻し・競合時は [委任が止まったとき・差分を反映できないとき](references/recovery.md) に従う。
4. 統合後、担当範囲と完了条件に沿って変更を確認し、実行できなかった項目は未確認として記録する（単発の直接編集（非 worktree）で、委任先が最終編集後に実行した指定コマンドの終了コード 0・結果行をメインが確認でき、その後の作業ツリー・実行条件が変わっていない場合のみ統合後の再実行を省ける）。必要な画面確認の後、ユーザーが省くよう頼んだ場合を除き統合差分を `review-changes` で確認する。予定したレビュアー全員の結果が揃わなければ未レビューと明記し、完了を保留する。

## Claude Code での実行

`haiku-implementer` と作業ルート境界・破壊的操作を検査する `guard.sh` hook を使う（hook とサブエージェントのリンク同一性は、worktree 使用時は `worktree.py prepare` が検査し、直接編集時は導入・更新時の `/check-skills` で事前に確認する）。共通方針どおり単発・非並行かつ担当ファイルが clean で、対象リポジトリに未片づけの worktree がなく、さらに対象リポジトリの物理ルートが現在セッションの作業ルートと一致する場合に限り、worktree を作らず直接委任できる（別 checkout を対象にする場合や隔離が必要な場合は `worktree.py prepare` を使う）。

1. 隔離が必要な場合は独立した worktree と指示書雛形を準備する。依存フォルダをリンクするため `--link-deps` を付ける（依存のインストールや更新は委任しない）。

   ```bash
   python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/worktree.py" prepare --product claude-code [--cd <dir>] --link-deps --include-instructions --lock-command "${CLAUDE_SKILL_DIR}/scripts/locked.sh"
   ```

   worktree を準備した場合は出力された実行フォルダの `prompt.md` の `<task>` 欄に要件、完了条件、担当ファイル、参考箇所、確認方法を書く。DB や Docker を使う確認は [worktree で DB・Docker の確認を行う](references/worktree-docker.md) に従い、専用 worktree と `locked.sh` を使える範囲だけ依頼する。

2. Agent の `subagent_type: haiku-implementer` を指定し、`model` と `effort` は省いて定義の Haiku 5.5 / max を使う。worktree を使う場合は実行フォルダの `prompt.md` と `worktree` の絶対パスを渡し、直接編集では対象リポジトリの絶対パス・要件・完了条件・担当ファイル・参考箇所・確認方法を渡す。並行に任せる場合は同じターンで起動する。

3. 完了後に差分を確認して統合する（worktree を使った場合は下記で統合し、`worktree.py diff <実行フォルダ> --stat` で変更ファイル・行数サマリーを確認できる。`apply` は反映成功後に worktree を自動で片づけ、残したい場合のみ `--keep` を付ける。直接編集の場合は共通手順どおり担当パスの追跡済み差分とリポジトリ全体の未追跡・担当外変更の有無を確認する）。

   ```bash
   python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/worktree.py" diff <実行フォルダ> [--stat]
   python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/worktree.py" apply <実行フォルダ>
   ```

   差し戻しは、worktree 使用時は実行フォルダの `feedback.md` に書いて、直接編集時は依頼メッセージ本文に修正内容を書いて、同じ `haiku-implementer` に送る。中断・競合時は [委任が止まったとき・差分を反映できないとき](references/recovery.md) に従う。
