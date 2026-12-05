# 委任が止まったとき・差分を反映できないとき

- 委任先を起動できない場合は理由を伝えてメインが実装する。途中で中断した場合は `worktree.py diff` で残った差分を確認し、同じ worktree で続けるか破棄するかを判断する。
- 要件違いや作り直しは、問題・期待結果・根拠を伝えて同じ worktree で修正させ、修正後に `worktree.py diff` で差分全体を取り直す。差し戻しは 2 回までを目安にする。
- `worktree.py apply` が競合や中断で止まった場合は worktree を残す。中断直後は同じ `worktree.py apply` で反映状態を照合し、自動で判定できない場合や競合時は、保存した差分と対象ファイルを読んでメインが解消する。
- `worktree.py apply --cleanup` で反映自体は完了したのに片づけだけ失敗した場合（ロック等や確定直後の中断）は、`apply` を再実行せず `worktree.py cleanup <実行フォルダ>` だけを再実行する（途中削除で `.git` が欠けて `cleanup` が通らない場合は、残存ファイルと本体を確認してから手動で片づけ、`git worktree prune` で登録を整理する）。反映後に worktree へ追加編集が入って止まった場合は、むやみに `--discard` せず `worktree.py diff` で差分を確認して判断する。
- 手動で反映した場合は、必要な変更がすべて統合済みであることを照合してから `worktree.py cleanup --discard <実行フォルダ>` で worktree を片づける。必要な変更が残っている場合は worktree を保つ。
