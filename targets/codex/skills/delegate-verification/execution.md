## Codex での実行

短い出力で成否が分かる確認は Root が行い、テスト全体・複数検査・長い CI ログの切り分けを Luna に任せる。スクリプトはこのスキルのディレクトリを基準に `scripts/changes.py` を実行する。

```bash
python3 -I -S -B scripts/changes.py prepare --product codex [--cd <dir>]
```

`luna-checker` を選ぶ。専用 agent を使えない場合の代行委任は `gpt-6-luna` と `max` の両方が指定可能なときだけ行う。コマンドごとのログと終了コードを残すよう依頼する。

```bash
python3 -I -S -B scripts/changes.py check <実行フォルダ>
```

失敗した確認だけを同じ委任先に再実行する場合は、先に `snap` で現在の状態を取り直してから再度 `check` する。

```bash
python3 -I -S -B scripts/changes.py snap <実行フォルダ>
```
