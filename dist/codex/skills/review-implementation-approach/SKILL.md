---
name: review-implementation-approach
description: "実装方法・データ構造・移行などの設計判断と前提を、提案・実装前に独立レビューする。"
---

# 実装方針をレビューする

設計レビューの依頼を受けたときや、設計判断を伴う案を提示・実装する前に使う。方針が一通りの場合やレビュー不要の指定がある場合は自動起動しない。

1. 指定の設計書か会話中の最新案を使う。計画・実装の依頼で案がなければ、調査をもとに方針と根拠をまとめる。レビューだけの依頼で対象が不明なら確認する。
2. 要件・利用前提・対象外・決定事項を `requirements.md`、案と根拠を `design.md` にまとめる。根拠となる checkout 内のファイルは `--reference` で添え、全担当に同じ資料と Root の推論レベルを渡す。
3. 要件と根拠を照合して [指摘の採否](references/review-judgment.md) と [再レビューの要否](references/review-followup.md) を判断する。
4. 採用した指摘を反映し、依頼に応じて案を提示するか実装に進む。レビューだけの依頼では原案を保ち、指摘と修正案を返す。

## Codex での実行

未設定時の担当は Astra。`$configure-reviews` の設計用設定を使い、単発指定は `--team`（複数可）を渡す。

`exec --prepare-only` で実行フォルダ作成と入力固定を 1 コマンドで行える。要件と設計案は対象 checkout 外の一時ファイル（`/tmp/<slug>-requirements.md`・`/tmp/<slug>-design.md` 等）に用意して `--requirements-file <要件ファイル>`・`--design-file <設計ファイル>` で渡す。

```bash
agent-skills review --product codex exec plan <slug> --requirements-file <要件ファイル> --design-file <設計ファイル> [--team <担当>] [--cd <dir>] [--reference <参照ファイル>] --prepare-only
```

段階実行する場合は `new-run` 後に `requirements.md`・`design.md` を記入して `prepare` する。

```bash
agent-skills review --product codex new-run plan <slug> [--team <担当>]
agent-skills review --product codex prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>]
```

出力か `run.json` で共有範囲と [担当](references/reviewers.md) を確認し、[起動・記録の手順](references/review-workflow.md) に従ってサブエージェントと外部 CLI 担当を同じターンで並列起動する。

```bash
agent-skills review --product codex run <実行フォルダ> [--only <担当>] [--effort <level>] [--timeout <秒>]
agent-skills review --product codex record <実行フォルダ> <自社担当> [--effort <level>]
```

以下はネットワーク・認証・ホーム配下の設定・Git 一時領域へのアクセスが必要なため、サンドボックス外（ホスト）で実行する: `agent-skills review`
