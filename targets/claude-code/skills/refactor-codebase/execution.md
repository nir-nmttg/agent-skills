## Claude Code での実行

開始前の探索と最終差分の確認は Claude が行い、広く機械的な変更は `delegate-implementation`、長いテスト・lint 確認は `delegate-verification` に任せてよい。変更後の確認と `review-architecture` / `review-changes` の全担当完了を経てから、対象パスを明示してコミットする。
