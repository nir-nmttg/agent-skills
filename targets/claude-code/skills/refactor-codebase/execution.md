## Claude Code での実行

範囲決定と最終差分の確認は Claude が行い、広い探索は原則 `delegate-exploration`、まとまった変更は原則 `delegate-implementation`、全体確認は原則 `delegate-verification` に委任する。変更後の確認と `review-changes` の全担当完了を経てから、対象パスを明示してコミットする。
