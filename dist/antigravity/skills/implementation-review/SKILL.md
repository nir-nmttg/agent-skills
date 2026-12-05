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

## Antigravity で実行する

担当は保存した組み合わせを使う。未設定時は Neon が担当する。

```bash
python3 -I -S -B <review.py> new-run implementation-review <slug>
```

依頼と受け入れ条件を `requirements.md` に書く。

```bash
python3 -I -S -B <review.py> prepare <実行フォルダ> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--reference <参照ファイル>]
python3 -I -S -B <review.py> run <実行フォルダ> [--only <担当>] --effort <Rootの推論レベル>
```

`run` の前に、選んだ担当へ共有する範囲を `prompt.md` で確認する。全担当に Root の推論レベルを渡す（モデルの上限を超える場合はそのモデルの上限で実行される）。[実行結果と再レビュー](references/workflow.md)・[担当と認証](references/reviewers.md) を参照する。
