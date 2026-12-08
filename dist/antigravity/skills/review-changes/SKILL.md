---
name: review-changes
description: "動作・テスト・指示・文書の意味や構造（配置・責務・依存・共通化）を変える Git 差分があるとき、完了報告・コミット・PR の前に必ず起動し、不具合・回帰と設計整合を独立レビューする。"
---

# 実装の差分をレビューする

動作、テスト、スキル指示、文書の意味を変える差分、または配置・責務・依存・共通化など構造上の判断を含む差分があり、差分から不具合・回帰・要件漏れ・設計不整合を見つけられるときに使う（両方該当する場合も起動は 1 回）。差分に判断材料がない場合、表記や整形のみで動作・構造・意味を変えない修正、Git 管理外の対象、またはユーザーが省くよう頼んだ場合は自動起動を省く。

実装作業では必要なテスト・画面確認の後、完了報告・コミット・PR の前に行う。

1. 要件、受け入れ条件、既存契約、利用前提（呼び出し元の範囲等）と非スコープを `requirements.md` にまとめ、差分の範囲を確定して独立したレビュアーに同じ固定入力を渡す。構造判断を含む変更や `review-plan` を経た実装では、確定した設計方針・決定済みの制約・意図した例外も `requirements.md` に含める（checkout 外の設計書は `--reference` に渡さず、再レビューにも自動継承させる）。checkout 内の比較対象として、契約変更時は主要な呼び出し元、構造判断時は同層の既存実装を 1〜2 件 `--reference` で渡す。担当は `configure-reviews` の実装用設定に従い、全担当に Root の推論レベルを渡す。
2. 要件との食い違い、指摘が起きる条件・影響、明文化された規則と実装上の慣習の区別を対象コードで調べる。採否は [レビュー指摘の採否](references/review-judgment.md) に従い、判断と必要な追試を記録する（複数参照ファイルを読む場合は同一ターンで並列読取する）。予定した担当のうち結果を返さない担当があれば未確認として報告し、委任実装を含む変更では完了を保留する。
3. 採用した指摘を直したら影響範囲を確かめる。再レビューの要否・範囲・上限は [再レビューの要否と範囲](references/review-followup.md) を使う。

## Antigravity での実行

未設定時の担当は Neon。`/configure-reviews` で実装用担当を保存していればその組み合わせを使う。その回だけ担当を指定する場合は `--team`（複数可）を渡す。

共有範囲（`--base` / `--commit` / `--path` 等）を明示して事前に確定できる通常レビューでは、短い依頼・受け入れ条件・既存契約は `--requirements '<要件>'` で直接渡して一時ファイル作成を省き、長文や複数入力はサンドボックス内の対象 checkout 外の一時ファイル（`/tmp` 等）へ用意して `--requirements-file <要件ファイル>` を使い、`exec` で作成・固定・並列実行を 1 コマンドで行える。範囲オプションを省略する場合や固定資料を確認してから外部送信したい場合は `--prepare-only` を付けるか、`new-run`・`prepare`・`run` を段階実行する。

```bash
agent-skills review exec review-changes <slug> --requirements '<要件>' [--team <担当>] [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>] [--prepare-only]
agent-skills review exec review-changes <slug> --requirements-file <要件ファイル> [--team <担当>] [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>] [--prepare-only]
```

段階実行・再試行・再レビューには次を使う（段階実行時は `new-run` のあとに実行フォルダの `requirements.md` へ依頼・受け入れ条件・既存契約を記入してから `prepare` する。一部担当の失敗時は `exec` を再実行せず同じ `<実行フォルダ>` に `run` を使う）。

```bash
agent-skills review new-run review-changes <slug> [--team <担当>]
agent-skills review prepare <実行フォルダ> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>]
agent-skills review run <実行フォルダ> [--only <担当>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>]
agent-skills review record <実行フォルダ> root --effort <Rootの推論レベル> --model <Rootのモデル名>
```

共有範囲はコマンド出力または `run.json` で確認する。全担当に Root の推論レベルと `--root-model <Rootのモデル名>` を渡す（修正箇所の再レビューは `followup-reviewer` で実行し `record` で記録する）。[起動・記録と再レビュー](references/review-workflow.md)・[担当と経路](references/reviewers.md) を参照する。

以下はネットワーク・認証・ホーム配下の設定・Git 一時領域へのアクセスが必要なため、サンドボックス外（ホスト）で実行する: `agent-skills review`
