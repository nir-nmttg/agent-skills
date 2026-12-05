## Antigravity での実行

実装と指定されたテストは、短い編集や短いテストも含めて Root と同じ推論レベルの Gemini 4 Hydrogen に任せる。Root のモデル・推論レベルを確認できない場合は委任を開始しない。標準 Orchestrator の handoff 判定と `run_hydrogen.py` の成否判定（`denied_actions` や権限拒否・空応答時は未完了扱い）は [Hydrogen への委任条件](references/hydrogen.md) に従う。スクリプトはこのスキルのディレクトリを基準に実行する。

1. 独立した worktree と指示書雛形を準備する。

   ```bash
   python3 -I -S -B scripts/worktree.py prepare --product antigravity [--cd <dir>]
   ```

   出力された実行フォルダの `prompt.md` に要件、完了条件、担当ファイル、参考箇所、確認方法を書く。参照パスは worktree 内の相対パスを原則とし、ファイルの移動・削除は `git mv`/`git rm` ではなく通常操作（`mv`/`rm` 等）で行うよう伝える。

2. 標準 Orchestrator を使わない場合は、worktree を作業ディレクトリにして同じ Root effort で `--role implement` を付けて Hydrogen を起動する。

   ```bash
   python3 -I -S -B scripts/run_hydrogen.py run --role implement --root-model <選択中のRootモデル> --root-effort <Rootのeffort> --cd <実行フォルダ>/worktree --prompt-file <実行フォルダ>/prompt.md
   ```

3. 完了後に差分を確認して統合し、成功後に片づける。途中失敗や権限拒否で部分編集が残った場合・競合時は [委任が止まったとき・差分を反映できないとき](references/recovery.md) に従って `worktree.py diff` で差分を確認し、再開するか worktree を作り直すかを判断する。

   ```bash
   python3 -I -S -B scripts/worktree.py diff <実行フォルダ>
   python3 -I -S -B scripts/worktree.py apply <実行フォルダ>
   python3 -I -S -B scripts/worktree.py cleanup <実行フォルダ>
   ```
