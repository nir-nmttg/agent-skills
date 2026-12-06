## Codex での実行

専用 CLI `agent-skills worktree` を使う。

1. 独立した worktree と指示書雛形を準備する。

   ```bash
   agent-skills worktree prepare [--cd <dir>]
   ```

2. `luna-implementer` に作業場所の絶対パス、担当パス、確定済みの確認方法を渡す。専用 agent 定義が使えない代行依頼は `{{agent_model:luna-implementer}}` と `{{agent_effort:luna-implementer}}` の両方を指定できる場合にだけ行う。安全に編集場所を絞れなければ、読み取りと周辺行を含む unified diff の提案までにする。差分の提案を受け取った場合は、メインが内容と対象パスを確認してから準備した worktree に適用する。

3. 完了後に差分を確認して統合する（`apply` は反映成功後に worktree を自動で片づける。残したい場合のみ `--keep` を付ける）。中断・競合時は [委任が止まったとき・差分を反映できないとき](references/recovery.md) に従う。

   ```bash
   agent-skills worktree diff <実行フォルダ>
   agent-skills worktree apply <実行フォルダ>
   ```
