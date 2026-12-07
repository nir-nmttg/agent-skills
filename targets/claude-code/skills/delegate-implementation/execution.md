## Claude Code での実行

`haiku-implementer` と作業ルート境界・破壊的操作を検査する `guard.sh` hook を使う。共通方針どおり単発・非並行かつ担当ファイルが clean で、対象リポジトリに未片づけの worktree がなく、さらに対象リポジトリの物理ルートが現在セッションの作業ルートと一致する場合に限り、worktree を作らず直接委任できる（別 checkout を対象にする場合や隔離が必要な場合は `worktree.py prepare` を使う）。

1. まず `guard.sh --self-check` で hook とサブエージェントのリンクを確かめる（直接編集時も実行する）。

   ```bash
   bash "${CLAUDE_SKILL_DIR}/scripts/guard.sh" --self-check
   ```

   隔離が必要な場合は続けて独立した worktree と指示書雛形を準備する。依存フォルダをリンクするため `--link-deps` を付ける（依存のインストールや更新は委任しない）。

   ```bash
   python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/worktree.py" prepare --product claude-code [--cd <dir>] --link-deps --include-instructions --lock-command "${CLAUDE_SKILL_DIR}/scripts/locked.sh"
   ```

   worktree を準備した場合は出力された実行フォルダの `prompt.md` の `<task>` 欄に要件、完了条件、担当ファイル、参考箇所、確認方法を書く。DB や Docker を使う確認は [worktree で DB・Docker の確認を行う](references/worktree-docker.md) に従い、専用 worktree と `locked.sh` を使える範囲だけ依頼する。

2. Agent の `subagent_type: haiku-implementer` を指定し、`model` と `effort` は省いて定義の Haiku 5.5 / {{agent_effort:haiku-implementer}} を使う。worktree を使う場合は実行フォルダの `prompt.md` と `worktree` の絶対パスを渡し、直接編集では対象リポジトリの絶対パス・要件・完了条件・担当ファイル・参考箇所・確認方法を渡す。並行に任せる場合は同じターンで起動する。

3. 完了後に差分を確認して統合する（worktree を使った場合は下記で統合し、`worktree.py diff <実行フォルダ> --stat` で変更ファイル・行数サマリーを確認できる。`apply` は反映成功後に worktree を自動で片づけ、残したい場合のみ `--keep` を付ける。直接編集の場合は共通手順どおり担当パスの追跡済み差分とリポジトリ全体の未追跡・担当外変更の有無を確認する）。

   ```bash
   python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/worktree.py" diff <実行フォルダ> [--stat]
   python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/worktree.py" apply <実行フォルダ>
   ```

   差し戻しは、worktree 使用時は実行フォルダの `feedback.md` に書いて、直接編集時は依頼メッセージ本文に修正内容を書いて、同じ `haiku-implementer` に送る。中断・競合時は [委任が止まったとき・差分を反映できないとき](references/recovery.md) に従う。
