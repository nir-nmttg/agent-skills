## Antigravity での実行

確認コマンドは短いテストも含めて Root と同じ推論レベルの Gemini 4 Hydrogen に任せ、結果の出力が短くても Root が読み直す。Root のモデル・推論レベルを確認できない場合は委任を開始しない。標準 Orchestrator の handoff 判定と `run_hydrogen.py` の成否判定は [Hydrogen への委任条件](references/hydrogen.md) に従う。スクリプトはこのスキルのディレクトリを基準に実行する。

1. 実行前の作業ツリーとステージを記録する。

   ```bash
   python3 -I -S -B scripts/changes.py prepare --product antigravity [--cd <dir>]
   ```

2. 実行フォルダにコマンド・条件・ログ保存先を記した `prompt.md` を置き、標準 Orchestrator を使わない場合は `--deny-workspace-writes` を付けて Hydrogen を起動する（シェルから動くテストの副作用は `changes.py check` で確認し、一時出力先はプロジェクト外を指定する）。

   ```bash
   python3 -I -S -B scripts/run_hydrogen.py run --root-model <選択中のRootモデル> --root-effort <Rootのeffort> --deny-workspace-writes --cd <対象ディレクトリ> --prompt-file <実行フォルダ>/prompt.md
   ```

3. 終了後に状態を比較する。失敗項目だけを再実行する場合は先に `snap` で状態を取り直す。

   ```bash
   python3 -I -S -B scripts/changes.py check <実行フォルダ>
   python3 -I -S -B scripts/changes.py snap <実行フォルダ>
   ```
