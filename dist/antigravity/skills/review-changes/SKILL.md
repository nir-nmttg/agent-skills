---
name: review-changes
description: "動作・テスト・指示・文書の意味を変える Git 差分があるとき、完了報告・コミット・PR の前に必ず起動し、独立レビューで不具合や回帰を確かめる。"
---

# 実装の差分をレビューする

動作、テスト、スキル指示、文書の意味が変わり、差分から不具合・回帰・要件漏れを見つけられるときに使う。差分に判断材料がない場合、意味を変えない修正、Git 管理外の対象、またはユーザーが省くよう頼んだ場合は自動起動を省く。

実装作業では必要なテスト・画面確認・設計適合レビューの後、完了報告・コミット・PR の前に行う。

1. 要件、受け入れ条件、既存契約、差分の範囲をまとめ、独立したレビュアーに同じ固定入力を渡す。担当は `configure-reviews` の差分用設定に従い、全担当に Root の推論レベルを渡す。
2. 要件との食い違いと指摘が起きる条件・影響を対象コードで調べる。採否は [レビュー指摘の採否](references/review-judgment.md) に従い、判断と必要な追試を記録する。予定した担当のうち結果を返さない担当があれば未確認として報告し、委任実装を含む変更では完了を保留する。
3. 採用した指摘を直したら影響範囲を確かめる。再レビューの要否・範囲・上限は [再レビューの要否と範囲](references/review-followup.md) を使う。

## Antigravity での実行

未設定時の担当は Carbon。`/configure-reviews` で差分用担当を保存していればその組み合わせを使う。その回だけ担当を指定する場合は `--team`（複数可）を渡す。

```bash
agent-skills review new-run review-changes <slug> [--team <担当>]
```

実行フォルダの `requirements.md` に依頼、受け入れ条件、既存契約を書く。比較に使う既存ファイルは `--reference` で添える。

```bash
agent-skills review prepare <実行フォルダ> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--reference <参照ファイル>]
agent-skills review run <実行フォルダ> [--only <担当>] --effort <Rootの推論レベル> [--root-model <Rootのモデル名>] [--timeout <秒>]
agent-skills review record <実行フォルダ> root --effort <Rootの推論レベル> [--model <Rootのモデル名>]
```

`run` の前に、選んだ担当へ共有する範囲を `prompt.md` で確認する。全担当に Root の推論レベルを渡し、Gemini 以外が Root の場合は `--root-model` も渡す（修正箇所の再レビューは `followup-reviewer` で実行し `record` で記録する）。[起動・記録と再レビュー](references/review-workflow.md)・[担当と経路](references/reviewers.md) を参照する。

以下はネットワーク・認証・ホーム配下の設定・Git 一時領域へのアクセスが必要なため、サンドボックス外（ホスト）で実行する: `agent-skills review`
