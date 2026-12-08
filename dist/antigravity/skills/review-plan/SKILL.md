---
name: review-plan
description: "複数の選択肢や前提判断を含む設計案・実装計画を提示または実装する前に必ず起動し、独立レビューで要件と根拠を確かめる。"
---

# 設計や実装計画をレビューする

レビューを明示的に頼まれたとき、または実装方法・データ・移行などの選択を含む案を提示・実装する前に使う。一通りの方針しかない変更や、ユーザーがレビュー不要とした場合は自動では起動しない。

1. 指定された設計書か会話中の最新案を対象にし、要件、利用前提（内部限定か公開か等）、今回やらないこと（非スコープ）、決定済みの事項を `requirements.md` にそろえる。案がなければ対象を確認する。探索で確認した実在する変更予定・根拠ファイルがある場合は、既存の `--reference` で渡して各担当の重複探索を抑える。
2. 独立したレビュアーに同じ固定入力を渡し、判断の理由と前提を確かめてもらう。担当は `configure-reviews` の設計用設定（通常は `Opus`・`Sol`・`Neon`）に従い、全担当に Root の推論レベルと `--root-model <Rootのモデル名>` を渡す。現在の Root が上位モデル（`Fable`・`Astra`・`Carbon`）のときは、保存済みの設計用担当の各社を自動で上位モデル（`fable`・`astra`・`carbon`）に切り替えて実行する（未設定の他社は追加しない。担当一覧全体を単発で上書きする場合は `--team` を使い、同社の通常・上位モデルは同時指定しない）。
3. 要件ごとの意見が食い違う場合は、該当箇所と根拠を照らして判断する。採否は [レビュー指摘の採否](references/review-judgment.md)、再レビューは [再レビューの要否と範囲](references/review-followup.md) に従う（複数参照ファイルを読む場合は同一ターンで並列読取する）。
4. 計画を作成中なら採用した指摘を案に反映する。レビューだけの依頼では原文を保ち、指摘と変更案を返す。

## Antigravity での実行

未設定時の担当は Neon。`/configure-reviews` で設計用担当を保存していればその組み合わせを使う。`--root-model <Rootのモデル名>` を渡すと、現在の Root が上位モデル（Carbon 等）のときに保存済み各社担当が自動で上位モデル（Carbon・Fable・Astra）に切り替わる。その回だけ担当一覧全体を上書きする場合は `--team`（複数可）を渡す。

短い要件や設計案は `--requirements '<要件>'`・`--design '<設計案>'` で直接渡して一時ファイル作成を省き、長文や複数入力（片方のみ長文との併用を含む）はサンドボックス内の対象 checkout 外の一時ファイル（`/tmp` 等）へ用意して `--requirements-file <要件ファイル>`・`--design-file <設計ファイル>` を使い、`exec` で作成・固定・並列実行を 1 コマンドで行える。固定資料を確認してから外部送信したい場合は `--prepare-only` を付けるか、`new-run`・`prepare`・`run` を段階実行する。

```bash
agent-skills review exec review-plan <slug> --requirements '<要件>' --design '<設計案>' [--team <担当>] [--cd <dir>] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>] [--prepare-only]
agent-skills review exec review-plan <slug> --requirements-file <要件ファイル> --design-file <設計ファイル> [--team <担当>] [--cd <dir>] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>] [--prepare-only]
```

段階実行・再試行・再レビューには次を使う（段階実行時は `new-run` のあとに実行フォルダの `requirements.md`・`design.md` を記入してから `prepare` する。一部担当の失敗時は `exec` を再実行せず同じ `<実行フォルダ>` に `run` を使う）。

```bash
agent-skills review new-run review-plan <slug> --root-model <Rootのモデル名> [--team <担当>]
agent-skills review prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>]
agent-skills review run <実行フォルダ> [--only <担当>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>]
agent-skills review record <実行フォルダ> root --effort <Rootの推論レベル> --model <Rootのモデル名>
```

共有範囲はコマンド出力または `run.json` で確認する。全担当に Root の推論レベルと `--root-model <Rootのモデル名>` を渡す（修正箇所の再レビューは `followup-reviewer` で実行し `record` で記録する）。[起動・記録と再レビュー](references/review-workflow.md)・[担当と経路](references/reviewers.md) を参照する。

以下はネットワーク・認証・ホーム配下の設定・Git 一時領域へのアクセスが必要なため、サンドボックス外（ホスト）で実行する: `agent-skills review`
