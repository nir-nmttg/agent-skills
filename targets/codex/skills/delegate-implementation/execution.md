## Codex の実行方法

要件が決まっていても、小さく簡単に確認できる修正はCodex Rootが直接行う。

```bash
python3 -I -S -B <このスキル>/scripts/worktree.py prepare [--cd <dir>]
```

`luna-implementer` に作業場所の絶対パス、担当パス、確定済みの確認方法を渡す。専用 agent 定義が使えない代行依頼は `gpt-6-luna` と `max` の両方を指定できる場合にだけ行う。安全に編集場所を絞れなければ、読み取りと周辺行を含む unified diff の提案までにする。

差分の提案を受け取った場合は、メインが内容と対象パスを確認してから、準備した worktree に適用する。その worktree の差分を保存して読み、合意した変更だけを統合する。

```bash
python3 -I -S -B <このスキル>/scripts/worktree.py diff <実行フォルダ>
python3 -I -S -B <このスキル>/scripts/worktree.py apply <実行フォルダ>
python3 -I -S -B <このスキル>/scripts/worktree.py cleanup <実行フォルダ>
```

変更差分を確認して `apply` し、成功後に `cleanup` する。反映に失敗したら作業フォルダを残し、`references/recovery.md` の該当手順を使う。
