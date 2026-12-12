---
name: review-changes
description: "動作・テスト・指示・文書の意味や、配置・責務・依存関係を変える Git 差分を、完了報告・コミット・PR 前に独立レビューする。"
---

# 実装の差分をレビューする

動作、テスト、スキル指示、文書の意味を変える差分、または配置・責務・依存・共通化など構造上の判断を含む差分があり、差分から不具合・回帰・要件漏れ・設計不整合を見つけられるときに使う（両方該当する場合も起動は 1 回）。差分に判断材料がない場合、表記や整形のみで動作・構造・意味を変えない修正、Git 管理外の対象、またはユーザーが省くよう頼んだ場合は自動起動を省く。

実装作業では必要なテスト・画面確認の後、完了報告・コミット・PR の前に行う。

同じ範囲・同じ差分のレビューが完了し、要件にも変更がない場合は、完了報告・コミット・PR のために重ねて実行しない。明示された再レビューや修正後の再確認は [再レビューの要否と範囲](references/review-followup.md) に従う。

1. 要件、受け入れ条件、既存契約、利用前提（呼び出し元の範囲等）と非スコープを `requirements.md` にまとめ、差分の範囲を確定して独立したレビュアーに同じ固定入力を渡す。構造判断を含む変更や `review-plan` を経た実装では、確定した設計方針・決定済みの制約・意図した例外も `requirements.md` に含める（checkout 外の設計書は `--reference` に渡さず、再レビューにも自動継承させる）。checkout 内の比較対象として、契約変更時は主要な呼び出し元、構造判断時は同層の既存実装を 1〜2 件 `--reference` で渡す。担当は `configure-reviews` の実装用設定に従い、全担当に Root の推論レベルを渡す。
2. 要件との食い違い、指摘が起きる条件・影響、明文化された規則と実装上の慣習の区別を対象コードで調べる。採否は [レビュー指摘の採否](references/review-judgment.md) に従い、判断と必要な追試を記録する。予定した担当のうち結果を返さない担当があれば未確認として報告し、委任実装を含む変更では完了を保留する。
3. 採用した指摘を直したら影響範囲を確かめる。再レビューの要否・範囲・上限は [再レビューの要否と範囲](references/review-followup.md) を使う。

## Codex での実行

未設定時の担当は Astra。`$configure-reviews` の実装用設定を使い、単発指定は `--team`（複数可）を渡す。

`exec --prepare-only` で実行フォルダ作成と入力固定を 1 コマンドで行える。長文は対象 checkout 外の一時ファイル（`/tmp` 等）に用意して `--requirements-file <ファイル>` で渡せる。

```bash
agent-skills review exec changes <slug> --requirements '<要件>' [--team <担当>] [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>] --prepare-only
```

段階実行する場合は `new-run` 後に `requirements.md` を記入して `prepare` する。

```bash
agent-skills review new-run changes <slug> [--team <担当>]
agent-skills review prepare <実行フォルダ> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>]
```

コマンド出力または `run.json` で共有範囲と担当を確認し、[起動・記録と再レビュー](references/review-workflow.md)・[担当と経路](references/reviewers.md) に沿って自社担当（サブエージェント）と外部 CLI 担当を同じターンで並列起動する（一部担当の失敗時は `exec` を再実行せず同じ `<実行フォルダ>` に `run` を使う）。

```bash
agent-skills review run <実行フォルダ> [--only <担当>] [--effort <level>] [--timeout <秒>]
agent-skills review record <実行フォルダ> <自社担当> [--effort <level>]
```

以下はネットワーク・認証・ホーム配下の設定・Git 一時領域へのアクセスが必要なため、サンドボックス外（ホスト）で実行する: `agent-skills review`
