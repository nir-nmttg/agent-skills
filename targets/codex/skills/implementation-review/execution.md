## Codex の担当と実行フラグ

通常は Sol と Terra。非同期状態変更、保存・削除・移行、外部呼び出し、権限・秘密、取り消せない操作がある差分では `--high-risk` で Astra と Sol にする。`--only sol|terra|astra` と比較範囲を runner に渡せる。同じ対象と観点の確認済み結果があれば自動実行を省き、ユーザーが明示して再依頼した場合は再実行する。

```bash
python3 -I -S -B <review.py> prepare implementation-review <入力ファイル> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted]
python3 -I -S -B <review.py> run <実行フォルダ> [--only sol|terra|astra] [--effort <level>] [--high-risk]
```

runner の前提と出力は `references/run.md` を参照する。入力と diff は共有可能な範囲だけに絞る。対象を分けられなければ起動を見送り、作業ツリーを読むレビュー中は変更しない。
