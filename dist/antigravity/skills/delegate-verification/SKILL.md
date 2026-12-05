---
name: delegate-verification
description: "テスト全体・lint・ビルド・CI の長い出力や失敗の切り分けを、Root と同じ推論レベルの Hydrogen に任せる。検証や結果の調査に使う。"
---

# 確認を委任する

確認コマンドと条件は依頼内容、変更の影響範囲、プロジェクトの規約から選ぶ。依存を追加・更新した場合は関連テストと脆弱性検査を含める。同じコード・設定・依存・共有サービス・実行条件で得た結果だけを再利用し、入力や条件が変わるか再実行を求められた場合は取り直す。実行結果と原因の見立てを受け取り、成否と未確認範囲を判断するのはメインが担う。

委任先は確認対象のソースや設定を変えず、自動修正・依存更新・マイグレーション・共有サービスの変更を伴わない確認に限定する。種類ごとの条件は [確認の種類ごとの扱い](references/checks.md) に従う。

1. 実行前の状態を記録し、コマンドと条件、ログ保存先を渡す。秘密情報は渡さない。
2. 確認中は対象の入力を保ち、終了後に状態を比較する。変更があれば、利用者の変更を残したまま意図しない差分の有無を調べる。
3. 必要なログを読み、成否、失敗時の対応、実行できなかった確認を報告する。同じ委任先で失敗項目だけを再実行する場合は、実行前の状態を取り直してから再度比較する。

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

以下はネットワーク・認証・ホーム配下の設定・Git 一時領域へのアクセスが必要なため、サンドボックス外（ホスト）で実行する: `scripts/changes.py`・`scripts/run_hydrogen.py`
