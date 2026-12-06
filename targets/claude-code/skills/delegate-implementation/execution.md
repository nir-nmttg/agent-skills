## Claude Code での実行

`haiku-implementer` と作業ルート境界・破壊的操作を検査する `guard.sh` hook を使う。単発・非並行かつ担当ファイルが clean な場合は worktree を作らず直接委任してもよい（並行作業時や担当ファイルに未コミット変更がある場合は下記の手順で worktree を準備する）。

1. `guard.sh --self-check` で hook とサブエージェントのリンクを確かめ、独立した worktree と指示書雛形を準備する。依存フォルダをリンクするため `--link-deps` を付ける（依存のインストールや更新は委任しない）。

   ```bash
   bash "${CLAUDE_SKILL_DIR}/scripts/guard.sh" --self-check
   python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/worktree.py" prepare --product claude-code [--cd <dir>] --link-deps --include-instructions --lock-command "${CLAUDE_SKILL_DIR}/scripts/locked.sh"
   ```

   出力された実行フォルダの `prompt.md` の `<task>` 欄に要件、完了条件、担当ファイル、参考箇所、確認方法を書く。DB や Docker を使う確認は [worktree で DB・Docker の確認を行う](references/worktree-docker.md) に従い、専用 worktree と `locked.sh` を使える範囲だけ依頼する。

2. Agent の `subagent_type: haiku-implementer` を指定し、`model` と `effort` は省いて定義の Haiku 5.5 / {{agent_effort:haiku-implementer}} を使う。実行フォルダの `prompt.md` と `worktree` の絶対パスを渡す。並行に任せる場合は同じターンで起動する。

3. 完了後に差分を確認して統合する（`apply` は反映成功後に worktree を自動で片づける。残したい場合のみ `--keep` を付ける）。

   ```bash
   python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/worktree.py" diff <実行フォルダ>
   python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/worktree.py" apply <実行フォルダ>
   ```

   差し戻しは実行フォルダの `feedback.md` に書いて同じ `haiku-implementer` に送る。中断・競合時は [委任が止まったとき・差分を反映できないとき](references/recovery.md) に従う。
