---
name: delegate-verification
description: "単体テスト1件からテスト全体、lint、ビルド、CI の失敗調査まで、Root と同じ推論レベルの Hydrogen に確認を任せる。"
---

# 確認を委任する

必要な確認は依頼内容、変更の影響範囲、プロジェクトの規約から選ぶ。

確認コマンドと条件は依頼内容、変更の影響範囲、プロジェクトの規約から選ぶ。実行結果と原因の見立てを受け取り、成否と未確認範囲を判断するのはメインが担う。

委任先は確認対象のソースや設定を変えず、自動修正・依存更新・共有環境更新を伴わない確認に限定する。

1. 実行前の状態を記録し、コマンドと条件が分かる範囲を渡す。秘密情報は渡さない。
2. 確認中は対象の入力を保ち、終了後に状態を比較する。変更があれば、利用者の変更を残したまま意図しない差分の有無を調べる。
3. 必要なログを読み、成否、失敗時の対応、実行できなかった確認を報告する。

## Antigravityでの実行方法

確認コマンドは Gemini 4 Hydrogen に任せ、短いテストもRootと同じeffortを指定する。検証中に対象のソースや設定を変更せず、自動修正・依存更新・共有環境更新を伴う確認は委任しない。

CLIでは現在の会話で `/model` と `/effort` を確認し、選択中の Root モデルとその推論レベルを記録する。画面の `Extra` は `xhigh` として指定する。標準OrchestratorでPlanner が選択中の Root、Executor が Hydrogen で、両effortが一致すると確認できている場合は、そのhandoffを使いrunnerを起動しない。標準 Orchestrator を使わない Rootの場合、runnerはPATH上または `~/.local/bin/agy` の `agy` を探し、model IDと実際のstream-json結果を検査する。Hydrogenのeffortを確認できない、`init.model` が指定variantと異なる、`result.status` が `SUCCESS` でない、応答が空の場合は成功とみなさない。Rootが続ける場合もRoot代行と明記する。

1. 実行前の作業ツリーとステージを記録する。

   ```bash
   python3 -I -S -B <このスキル>/scripts/changes.py prepare [--cd <dir>]
   ```

2. 実行フォルダに、コマンドと条件、ログ保存先を記した `prompt.md` を置く。作業場所を対象ディレクトリにし、同じRoot effortのHydrogenを起動する。`--deny-workspace-writes` はファイル編集ツールによる作業場所への書き込みを拒否し、`--sandbox` はrunnerが有効にする。シェルから動くテストの副作用は別途確認する。テストの一時出力先が必要ならプロジェクト外の一時ディレクトリを指定する。

   ```bash
   python3 -I -S -B <このスキル>/scripts/run_hydrogen.py run --root-model <選択中のRootモデル> --root-effort <Rootのeffort> --deny-workspace-writes --cd <対象ディレクトリ> --prompt-file <実行フォルダ>/prompt.md
   ```

3. 終了後に状態を比較する。差分があれば元に戻さず、利用者の変更を保ったまま意図しない変更の有無を調べる。

   ```bash
   python3 -I -S -B <このスキル>/scripts/changes.py check <実行フォルダ>
   ```

DB、Docker、CI、依存、カバレッジの追加条件は `references/checks.md` を読む。出力が短くてもHydrogenの結果をRootが読み直す。
