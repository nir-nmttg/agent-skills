# Antigravity で Hydrogen に委任する条件

1. **Root のモデルと推論レベルの確認**
   - CLI では現在の会話で `/model` と `/effort` を確認し、選択中の Root モデルと推論レベルを確かめる。画面の `Extra` は CLI の `xhigh` として指定する。
   - Root のモデルや推論レベルが空、`auto`、取得不能、または Hydrogen が提供しない値の場合は推測せず、委任を開始しない。
2. **標準 Orchestrator の handoff 判定**
   - 現在の会話が標準 Orchestrator で、Planner が選択中の Root、Executor が Hydrogen、両者の推論レベルが一致し、作業場所も正しいと確認できる場合は、標準 handoff に委任し `run_hydrogen.py` や別の `agy` を二重起動しない。
   - CLI v1.5.14 以降は `/model` の Orchestrator 行から Tab で Executor と effort を確認できる。アプリでは Model selector と Settings > Models > Orchestrator Settings を確認する。
3. **`run_hydrogen.py` による分離起動と成否判定**
   - 標準 Orchestrator を使わない Root では、このスキルのディレクトリを基準に `scripts/run_hydrogen.py` を実行する。runner は PATH 上または `~/.local/bin/agy` の `agy` を探し、`agy models` で対象 effort の Hydrogen モデルが利用可能かを確認したうえで `--sandbox --output-format stream-json` で起動する。
   - `init.model` が `gemini-4-hydrogen-<Rootのeffort>` と一致し、`result.status` が `SUCCESS` で応答が空でない場合だけ成功として扱う。
   - モデル・effort・ログイン状態を確認できない場合や失敗した場合は Hydrogen 委任の未完了として記録する。Root が代わりに作業を続ける場合も Hydrogen 完了とは扱わず、Root による代行と明記する。
