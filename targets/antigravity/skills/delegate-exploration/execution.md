## Antigravity での実行

広い読み取り専用の探索を Root と同じ推論レベルの Gemini 4 Hydrogen に任せる。Root のモデル・推論レベルを確認できない場合は委任を開始しない。標準 Orchestrator の handoff 判定や `run_hydrogen.py` の成否判定は [Hydrogen への委任条件](references/hydrogen.md) に従う。

標準 Orchestrator を使わない Root では、調査対象・質問・検索範囲を書いた `prompt.md` を用意し、このスキルのディレクトリを基準に `--mode plan --deny-workspace-writes` を付けて実行する。

```bash
python3 -I -S -B scripts/run_hydrogen.py run --root-model <選択中のRootモデル> --root-effort <Rootのeffort> --mode plan --deny-workspace-writes --cd <対象リポジトリ> --prompt-file <実行フォルダ>/prompt.md
```
