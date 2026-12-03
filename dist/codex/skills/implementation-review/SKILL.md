---
name: implementation-review
description: "git の差分を Sol と Terra に独立してレビューさせる。高リスクの変更は Astra と Sol を使う。動作や利用者に伝わる意味が変わる変更の完了報告・コミット・PR の前に使う。"
---

# 実装の差分をレビューする

動作、テスト、スキル指示、文書の意味が変わり、差分から不具合・回帰・要件漏れを見つけられるときに使う。差分に判断材料がない場合、意味を変えない修正、Git 管理外の対象、またはユーザーが省くよう頼んだ場合は自動起動を省く。

実装作業では必要なテスト・型チェック・lint の後、完了報告・コミット・PR の前に行う。

1. 要件、差分の範囲、確認内容をまとめ、リスクに応じた独立レビュアーを選ぶ。
2. 要件との食い違いと指摘が起きる条件・影響を対象コードで調べる。採否は [レビュー指摘の採否](references/review-judgment.md) に従い、判断と必要な追試を記録する。
3. 採用した指摘を直したら影響範囲を確かめる。再レビューの要否・範囲・上限は [再レビューの要否と範囲](references/review-followup.md) を使う。

## Codex の担当と実行フラグ

通常は Sol と Terra。非同期状態変更、保存・削除・移行、外部呼び出し、権限・秘密、取り消せない操作がある差分では `--high-risk` で Astra と Sol にする。`--only sol|terra|astra` と比較範囲を runner に渡せる。同じ対象と観点の確認済み結果があれば自動実行を省き、ユーザーが明示して再依頼した場合は再実行する。

```bash
python3 -I -S -B <review.py> prepare implementation-review <入力ファイル> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted]
python3 -I -S -B <review.py> run <実行フォルダ> [--only sol|terra|astra] [--effort <level>] [--high-risk]
```

runner の前提と出力は `references/run.md` を参照する。入力と diff は共有可能な範囲だけに絞る。対象を分けられなければ起動を見送り、作業ツリーを読むレビュー中は変更しない。
