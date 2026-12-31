---
name: review-code-changes
description: "動作・テスト・指示・文書の意味や、配置・責務・依存関係を変える Git 差分を、完了報告・コミット・PR 前に独立レビューする。"
---

# 実装の差分をレビューする

動作・テスト・指示・文書の意味やコードの構造が変わり、Git 差分から不具合・回帰・要件漏れ・設計の不整合を判断できるときに使う。表記・整形だけの変更やレビュー不要の指定がある場合は自動起動しない。

実装時は必要なテスト・画面確認の後、完了報告・コミット・PR の前に行う。要件・範囲・差分が同じなら、再確認の依頼がない限り完了済みの結果を使う。

1. 要件・受け入れ条件・既存契約・利用前提・対象外を `requirements.md` にまとめる。構造変更や MAGI の合議を経た実装では、採用した方針・制約・意図した例外と、権限・データ損失・復旧に関する懸念も含める。
2. 比較範囲を決め、契約変更なら主要な呼び出し元、構造変更なら同じ層の既存実装を checkout 内から 1〜2 件 `--reference` で添える。全担当に同じ差分・資料と Root の推論レベルを渡す。
3. 発生条件と影響をコードで確かめ、明文化された規則と慣習を区別して [指摘の採否](references/review-judgment.md) と必要な追試を記録する。結果が揃わない場合は未確認の担当を報告し、委任実装を含む変更では完了を保留する。
4. レビューだけの依頼では指摘と修正案を返す。修正も依頼範囲に含む場合は、採用した指摘を反映して影響範囲を確かめる。再確認には [再レビューの要否と範囲](references/review-followup.md) を使う。

## Antigravity での実行

未設定時の担当は Neon。`/configure-reviews` の設定を使い、単発変更は `--team`（複数可）を渡す。

共有範囲を事前に確定できる通常レビューは `exec` で作成・固定・並列実行を 1 コマンドで行える（範囲省略時や事前確認時は `--prepare-only` か下の段階実行を使う）。要件は対象 checkout 外の一時ファイル（`/tmp/<slug>-requirements.md` 等）に用意して `--requirements-file <要件ファイル>` で渡す。

```bash
agent-skills review --product antigravity exec changes <slug> --requirements-file <要件ファイル> [--team <担当>] [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>] [--prepare-only]
```

段階実行（`new-run` 後に `requirements.md` を記入して `prepare`）・再試行（一部失敗時は同じ `<実行フォルダ>` に `run`）・再レビュー（`followup-reviewer` 後に `record`）は次を使う。

```bash
agent-skills review --product antigravity new-run changes <slug> [--team <担当>]
agent-skills review --product antigravity prepare <実行フォルダ> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>]
agent-skills review --product antigravity run <実行フォルダ> [--only <担当>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>]
agent-skills review --product antigravity record <実行フォルダ> root --effort <Rootの推論レベル> --model <Rootのモデル名>
```

共有範囲はコマンド出力または `run.json` で確認する。起動・記録の詳細は [起動・記録と再レビュー](references/review-workflow.md)、担当とタイムアウトは [担当と経路](references/reviewers.md) を参照する。

以下はネットワーク・認証・ホーム配下の設定・Git 一時領域へのアクセスが必要なため、サンドボックス外（ホスト）で実行する: `agent-skills review`
