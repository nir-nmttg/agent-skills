## Antigravity での実行

広い読み取り専用の探索を Root と同じ推論レベルの Gemini 4 Hydrogen に任せる。Root のモデル・推論レベルを確認できない場合は委任を開始しない。標準 Orchestrator の handoff 判定や `run_hydrogen.py` の成否判定（`denied_actions` や権限拒否・空応答時は未完了扱い）は [Hydrogen への委任条件](references/hydrogen.md) に従う。

標準 Orchestrator を使わない Root では、調査対象・質問・検索範囲を書いた `prompt.md` を用意し、このスキルのディレクトリを基準に `--role explore` を付けて実行する（組み込みの読み取り・検索ツールのみ許可し、`write_file(*)`・`command(*)`・外部通信/MCP を遮断する）。

```bash
python3 -I -S -B scripts/run_hydrogen.py run --role explore --root-model <選択中のRootモデル> --root-effort <Rootのeffort> --cd <対象リポジトリ> --prompt-file <実行フォルダ>/prompt.md
```
