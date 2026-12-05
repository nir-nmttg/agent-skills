# 更新前に準備したレビューを再開する

`reviewers.json` がなく、`prompt.md`・`source.txt`・`scope.txt` がある実行フォルダでは、当時の担当と入力を引き継ぐ。Claude の回答は元の実行記録、GPT の回答は `review.md` を確認する。未実行の GPT 担当は同じフォルダに `review.sh --model <当時のモデルID> --effort <推論レベル> <実行フォルダ>` を渡す。

旧実行から全体を再レビューする場合は、当時の実行記録で担当を確認し、新しい通常実行の `--team` に全員を指定する。
