## Antigravity での実行

短い出力で成否が分かる確認は Root が行い、テスト全体・複数検査・長い CI ログの切り分けを Root と同じ推論レベルの Gemini 4 Hydrogen に任せる。Root のモデル・推論レベルを確認できない場合は委任を開始しない。標準 Orchestrator の handoff 判定と `run_hydrogen.py` の成否判定（`denied_actions` や権限拒否・空応答時は未完了扱い）は [Hydrogen への委任条件](references/hydrogen.md) に従う。スクリプトはこのスキルのディレクトリを基準に実行する。

1. 実行前の作業ツリーとステージを記録する。

   ```bash
   python3 -I -S -B scripts/changes.py prepare --product antigravity [--cd <dir>]
   ```

2. 実行フォルダにコマンド・条件・ログ保存先を記した `prompt.md` を置き、標準 Orchestrator を使わない場合は `--role verify` を付けて Hydrogen を起動する（`write_file(*)` と外部通信/MCP を遮断し、ログ出力はファイル書き込みツールではなくコマンドのリダイレクトで `/tmp` または `$TMPDIR` などプロジェクト外へ出す。シェルから動くテストの副作用は `changes.py check` で確認する）。

   ```bash
   python3 -I -S -B scripts/run_hydrogen.py run --role verify --root-model <選択中のRootモデル> --root-effort <Rootのeffort> --cd <対象ディレクトリ> --prompt-file <実行フォルダ>/prompt.md
   ```

3. 終了後に状態を比較する。失敗項目だけを再実行する場合は先に `snap` で状態を取り直す。

   ```bash
   python3 -I -S -B scripts/changes.py check <実行フォルダ>
   python3 -I -S -B scripts/changes.py snap <実行フォルダ>
   ```
