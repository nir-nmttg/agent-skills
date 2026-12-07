+++
name = "refactor-codebase"
description = "設計整合から文書同期までの6工程を、変更前後の確認と実装レビューを挟んで進める。"
invocation = "manual"
references = ["refactoring.md", "pr-merge.md"]
requires = ["align-architecture", "simplify-code", "restructure-code", "refine-tests", "reorder-declarations", "sync-docs", "report-in-japanese", "review-plan", "review-architecture", "review-changes", "delegate-implementation", "delegate-verification"]
+++

# プロジェクトを工程ごとに整備する

最初に共通の [リファクタリング基準](references/refactoring.md) と対象工程の `../<工程名>/SKILL.md` を同一ターンで並列一括読取し、全工程で適用する。範囲が指定されなければ、プロジェクトが所有するコード、テスト、利用・開発・運用文書を対象にする。生成物、依存パッケージ、外部から取り込んだコードは除外する。指摘だけを求められた場合は変更せず、提案を返す。push・PR・マージは依頼に含まれる場合だけ行う。

1. **開始前の把握**: 開始時の `HEAD` を控え、整備対象ファイルと重なる未コミット変更があれば先に退避またはコミットする（無関係なファイルの未コミット変更や通常ブランチはそのまま可）。既存のテスト・lint を実行して変更前の基準を把握する。`--steps` があれば指定工程だけを元の順番で進める。
2. **工程 1〜6 の整理**: 以下の順に最初に読み込んだ `../<工程名>/SKILL.md` の基準で整理する。小〜中規模は関連工程をまとめて変更してよく、大規模は工程ごとに区切る。設計選択を伴う場合は `review-plan` を使う。

| 順序 | 工程 | 目的 |
| --- | --- | --- |
| 1 | `align-architecture` | 現在の設計方針に沿う形へ戻し、後続が守る責務や依存の境界をはっきりさせる。 |
| 2 | `simplify-code` | 不要なコードや要件に対して過剰な抽象化・汎用化・防御処理を取り除く。 |
| 3 | `restructure-code` | 方針と責務の境界を保ち、重複や責務の混在、過度な分割を整理する。 |
| 4 | `refine-tests` | 実装の構造が落ち着いてから、検出力を保ってテストの重複や実装詳細への依存を整理する。 |
| 5 | `reorder-declarations` | 実装・テストの抽出や統合後に、ファイル内の宣言を読みやすい順に並べる。 |
| 6 | `sync-docs` | 最終実装に利用・開発・運用の説明と導線を合わせる。 |

3. **変更後の確認と品質ゲート**: 変更前と同じ条件でテスト・lint を再実行する（前後比較ではスナップショット自動更新 `-u` を使わない）。構造変更を含む場合は `review-architecture`、コミット前には必ず `review-changes` を実行し、`configure-reviews` の保存設定（未設定時は製品の既定担当）の全員完了を確認する。
4. **コミットと報告**: コミットを行う場合は、各コミット前にテストとレビュー完了を満たし、整備で変更したファイルだけを明示して（`git commit -- <対象パス...>`）既存の未コミット変更を巻き込まないようにする。最後に変更前後・確認結果・保留事項を報告する。PR のマージまで依頼された場合は [PR マージの条件](references/pr-merge.md) に従う。

{{execution}}
