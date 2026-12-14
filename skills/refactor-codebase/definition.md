+++
name = "refactor-codebase"
description = "設計整合から文書同期までの6工程を、変更前後の確認と実装レビューを挟んで進める。"
invocation = "manual"
references = ["refactoring.md", "pr-merge.md"]
requires = ["align-architecture", "simplify-code", "restructure-code", "refine-tests", "reorder-declarations", "sync-docs", "review-implementation-approach", "review-code-changes", "delegate-codebase-exploration", "delegate-implementation", "delegate-automated-checks"]
+++

# プロジェクトを工程ごとに整備する

対象工程（`--steps` 指定時はその工程のみを元の順で進める）の `../<工程名>/SKILL.md` と [リファクタリング基準](references/refactoring.md) に従う。push・PR・マージは依頼に含まれる場合だけ行う。

Root が範囲を決め、最終差分を確認する。広い調査は `delegate-codebase-exploration`、まとまった編集は `delegate-implementation`、全体確認は `delegate-automated-checks` の条件に従って委任する。

1. **開始前の把握**: 開始時の `HEAD` を控え、整備対象ファイルと重なる未コミット変更があれば先に退避またはコミットする（無関係なファイルの未コミット変更や通常ブランチはそのまま可）。既存のテスト・lint を実行して変更前の基準を把握する。
2. **工程 1〜6 の整理**: 以下の順に整理する（小〜中規模はまとめて変更してよく、大規模は工程ごとに区切る。編集対象や依存が重ならない作業・確認は並行に進めてよい）。設計選択を伴う場合は `review-implementation-approach` を使う。

| 順序 | 工程 | 目的 |
| --- | --- | --- |
| 1 | `align-architecture` | 現在の設計方針に沿う形へ戻し、後続が守る責務や依存の境界をはっきりさせる。 |
| 2 | `simplify-code` | 不要なコードや要件に対して過剰な抽象化・汎用化・防御処理を取り除く。 |
| 3 | `restructure-code` | 方針と責務の境界を保ち、重複や責務の混在、過度な分割を整理する。 |
| 4 | `refine-tests` | 実装の構造が落ち着いてから、検出力を保ってテストの重複や実装詳細への依存を整理する。 |
| 5 | `reorder-declarations` | 実装・テストの抽出や統合後に、ファイル内の宣言を読みやすい順に並べる。 |
| 6 | `sync-docs` | 最終実装に利用・開発・運用の説明と導線を合わせる。 |

3. **変更後の確認**: 変更前と同じ条件でテスト・lint を再実行する（前後比較ではスナップショット自動更新 `-u` を使わない）。整備した差分を `review-code-changes` に渡し、予定した全担当の完了を確認する。
4. **コミットと報告**: コミットする場合は各回の確認を済ませ、整備したファイルだけを `git commit -- <対象パス...>` で指定する。最後に変更前後・確認結果・保留事項を報告する。PR のマージまで依頼された場合は [PR マージの条件](references/pr-merge.md) に従う。
