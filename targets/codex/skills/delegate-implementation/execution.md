## Codex での実行

スクリプトはこのスキルのディレクトリを基準に `scripts/worktree.py` を実行する。

1. 独立した worktree と指示書雛形を準備する。

   ```bash
   python3 -I -S -B scripts/worktree.py prepare --product codex [--cd <dir>]
   ```

2. `luna-implementer` に作業場所の絶対パス、担当パス、確定済みの確認方法を渡す。専用 agent 定義が使えない代行依頼は `gpt-6-luna` と `max` の両方を指定できる場合にだけ行う。安全に編集場所を絞れなければ、読み取りと周辺行を含む unified diff の提案までにする。差分の提案を受け取った場合は、メインが内容と対象パスを確認してから準備した worktree に適用する。

3. 完了後に差分を確認して統合し、成功後に片づける。中断・競合時は [委任が止まったとき・差分を反映できないとき](references/recovery.md) に従う。

   ```bash
   python3 -I -S -B scripts/worktree.py diff <実行フォルダ>
   python3 -I -S -B scripts/worktree.py apply <実行フォルダ>
   python3 -I -S -B scripts/worktree.py cleanup <実行フォルダ>
   ```
