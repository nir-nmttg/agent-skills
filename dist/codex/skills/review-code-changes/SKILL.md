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

## Codex での実行

未設定時の担当は Astra。`$configure-reviews` の設定を使い、単発指定は `--team`（複数可）を渡す。

`exec --prepare-only` で実行フォルダ作成と入力固定を 1 コマンドで行える。要件は対象 checkout 外の一時ファイル（`/tmp/<slug>-requirements.md` 等）に用意して `--requirements-file <要件ファイル>` で渡す。

```bash
agent-skills review --product codex exec changes <slug> --requirements-file <要件ファイル> [--team <担当>] [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>] --prepare-only
```

段階実行する場合は `new-run` 後に `requirements.md` を記入して `prepare` する。

```bash
agent-skills review --product codex new-run changes <slug> [--team <担当>]
agent-skills review --product codex prepare <実行フォルダ> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>]
```

出力か `run.json` で共有範囲と [担当](references/reviewers.md) を確認し、[起動・記録の手順](references/review-workflow.md) に従ってサブエージェントと外部 CLI 担当を同じターンで並列起動する。

```bash
agent-skills review --product codex run <実行フォルダ> [--only <担当>] [--effort <level>] [--timeout <秒>]
agent-skills review --product codex record <実行フォルダ> <自社担当> [--effort <level>]
```

以下はネットワーク・認証・ホーム配下の設定・Git 一時領域へのアクセスが必要なため、サンドボックス外（ホスト）で実行する: `agent-skills review`
