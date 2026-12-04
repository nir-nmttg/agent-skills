## Codex の確認手順

短い出力で成否が分かる確認はRootが行い、テスト全体・複数検査・長いCIログの切り分けをLunaに任せる。

```bash
python3 -I -S -B <このスキル>/scripts/changes.py prepare [--cd <dir>]
```

`luna-checker` を選ぶ。専用 agent を使えない場合の代行委任は `gpt-6-luna` と `max` の両方が指定可能なときだけ行う。CI・依存・カバレッジの条件は `references/checks.md` を確認する。コマンドごとのログと終了コードを残すよう依頼する。

```bash
python3 -I -S -B <このスキル>/scripts/changes.py check <実行フォルダ>
```
