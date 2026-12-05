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
python3 -I -S -B <review.py> run <実行フォルダ> [--only <担当>] [--effort <level>]
```

実行前に固定した入力と担当を確認し、[起動・再試行の手順](references/run.md) に従う。
