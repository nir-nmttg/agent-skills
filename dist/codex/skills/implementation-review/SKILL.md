---
name: implementation-review
description: "動作・テスト・指示・文書の意味を変える Git 差分を、完了報告・コミット・PR の前に独立レビューする。"
---

# 実装の差分をレビューする

動作、テスト、スキル指示、文書の意味が変わり、差分から不具合・回帰・要件漏れを見つけられるときに使う。差分に判断材料がない場合、意味を変えない修正、Git 管理外の対象、またはユーザーが省くよう頼んだ場合は自動起動を省く。

実装作業では必要なテスト・型チェック・lint の後、完了報告・コミット・PR の前に行う。

1. 要件、差分の範囲、確認内容をまとめ、独立レビュアーに渡す。
2. 要件との食い違いと指摘が起きる条件・影響を対象コードで調べる。採否は [レビュー指摘の採否](references/review-judgment.md) に従い、判断と必要な追試を記録する。
3. 採用した指摘を直したら影響範囲を確かめる。再レビューの要否・範囲・上限は [再レビューの要否と範囲](references/review-followup.md) を使う。

## Codex で実行する

未設定時の担当は Sol。`$omni-review-config` で差分用の担当を保存してあれば、その組み合わせで実行する。

```bash
python3 -I -S -B <review.py> prepare implementation-review <入力ファイル> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted]
```

実行前に `prompt.md` と `review.json` の担当を確認し、[起動・記録の手順](references/run.md) で自社担当（サブエージェント）と外部 CLI 担当を並列起動する。外部 CLI 担当には次を使う。

```bash
python3 -I -S -B <review.py> run <実行フォルダ> --only <外部担当> [--effort <level>]
```

自社サブエージェントの返答は `<実行フォルダ>/<担当>/answer.md` に保存し、`record` で完了を記録する。

```bash
python3 -I -S -B <review.py> record <実行フォルダ> <自社担当> [--effort <level>]
```
