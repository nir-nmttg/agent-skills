---
name: delegate-implementation
description: "要件・担当範囲・確認方法が決まった実装や文書編集を、auto モードで Haiku 5.5 に任せる。独立した変更は worktree ごとに並行して進める。"
argument-hint: "[--cd <リポジトリ>] <実装してほしいこと>"
allowed-tools: "Bash(bash *delegate-implementation/scripts/guard.sh --self-check), Bash(python3 -I -S -B *delegate-implementation/scripts/worktree.py*), Read, Grep, Glob, Write(//**/artifacts/delegate-implementation/claude-code/**), Edit(//**/artifacts/delegate-implementation/claude-code/**)"
---

# 実装を委任する

要件、担当範囲、完了条件、確認方法が決まったコードや文書の編集に使う。設計の選択や原因調査、認証・認可・課金・公開範囲に関する重要な判断、小さく簡単に確認できる修正は、製品別の実行章で別の方針が定められていなければメインが担当する。委任先や隔離した作業場所を用意できないとき、または委任を省くよう求められたときもメインが実装する。

1. 変更対象と契約が重ならず、互いの結果を待たずに確かめられる仕事だけを並行にする。依存する変更は先行分を取り込んでから始める。並行作業時や担当ファイルに既存の未コミット変更がある場合は独立した Git worktree で隔離し、単発・非並行かつ担当ファイルが clean な場合は worktree を作らず対象リポジトリを直接編集してもよい。
2. 各作業に要件、完了条件、担当ファイル、参考箇所、確認方法を渡す。秘密情報は含めない。文書は残す事実やリンクで確かめ、テストの整理では検出する不具合と観測点を保つ。
3. 終了後に差分と、制約で止められた操作の影響を調べ、要件・担当範囲・既存の挙動に合う変更だけを統合する。中断・差し戻し・競合時は [委任が止まったとき・差分を反映できないとき](references/recovery.md) に従う。
4. 統合後、担当範囲と完了条件に沿って変更を確認し、実行できなかった項目は未確認として記録する。必要な設計適合・画面確認の後、ユーザーが省くよう頼んだ場合を除き統合差分を `review-changes` で確認する。予定したレビュアー全員の結果が揃わなければ未レビューと明記し、完了を保留する。

## Claude Code での実行

`haiku-implementer` と作業ルート境界・破壊的操作を検査する `guard.sh` hook を使う。単発・非並行かつ担当ファイルが clean な場合は worktree を作らず直接委任してもよい（並行作業時や担当ファイルに未コミット変更がある場合は下記の手順で worktree を準備する）。

1. `guard.sh --self-check` で hook とサブエージェントのリンクを確かめ、独立した worktree と指示書雛形を準備する。依存フォルダをリンクするため `--link-deps` を付ける（依存のインストールや更新は委任しない）。

   ```bash
   bash "${CLAUDE_SKILL_DIR}/scripts/guard.sh" --self-check
   python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/worktree.py" prepare --product claude-code [--cd <dir>] --link-deps --include-instructions --lock-command "${CLAUDE_SKILL_DIR}/scripts/locked.sh"
   ```

   出力された実行フォルダの `prompt.md` の `<task>` 欄に要件、完了条件、担当ファイル、参考箇所、確認方法を書く。DB や Docker を使う確認は [worktree で DB・Docker の確認を行う](references/worktree-docker.md) に従い、専用 worktree と `locked.sh` を使える範囲だけ依頼する。

2. Agent の `subagent_type: haiku-implementer` を指定し、`model` と `effort` は省いて定義の Haiku 5.5 / max を使う。実行フォルダの `prompt.md` と `worktree` の絶対パスを渡す。並行に任せる場合は同じターンで起動する。

3. 完了後に差分を確認して統合する（`apply` は反映成功後に worktree を自動で片づける。残したい場合のみ `--keep` を付ける）。

   ```bash
   python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/worktree.py" diff <実行フォルダ>
   python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/worktree.py" apply <実行フォルダ>
   ```

   差し戻しは実行フォルダの `feedback.md` に書いて同じ `haiku-implementer` に送る。中断・競合時は [委任が止まったとき・差分を反映できないとき](references/recovery.md) に従う。
