---
name: refactor-codebase
description: "設計整合から文書同期までの6工程を、変更前後の確認と差分レビュー、工程ごとのコミットを挟んで進める。"
disable-model-invocation: true
---

# プロジェクトを工程ごとに整備する

共通の [リファクタリング基準](references/refactoring.md) を最初に読み、全工程で適用する。この依頼には専用作業ブランチの作成と、改善できた工程のローカルコミットを含む。push・PR・マージは依頼に含まれる場合だけ行う。範囲が指定されなければ、プロジェクトが所有するコード、テスト、利用・開発・運用文書を対象にする。生成物、依存パッケージ、外部から取り込んだコードは除外する。指摘だけを求められた場合は変更せず、提案を返す。

対象範囲、工程、時間やトークンの上限を計画に反映する。`--steps` があれば指定された工程だけを元の順番で進める。開始時は Git の作業ツリーを clean に保ち、未コミットの変更がある場合はコミット・退避か別の作業場所を使う。

開始前の探索（設計文書、主要経路、設計上の制約、検証方法、未探索範囲）はメインが直接読み、`exploration.md` に記録する。関連する既存チェックの結果を基準（`baseline`）として残し、変更後も同じ条件で影響範囲を照合する。変更前に成功した必須確認を変更後に未実施のまま通さない。

| 順序 | 工程 | 目的 |
| --- | --- | --- |
| 1 | `align-architecture` | 現在の設計方針に沿う形へ戻し、後続が守る責務や依存の境界をはっきりさせる。 |
| 2 | `simplify-code` | 不要なコードや要件に対して過剰な抽象化・汎用化・防御処理を取り除く。 |
| 3 | `restructure-code` | 方針と責務の境界を保ち、重複や責務の混在、過度な分割を整理する。 |
| 4 | `refine-tests` | 実装の構造が落ち着いてから、検出力を保ってテストの重複や実装詳細への依存を整理する。 |
| 5 | `reorder-declarations` | 実装・テストの抽出や統合後に、ファイル内の宣言を読みやすい順に並べる。 |
| 6 | `sync-docs` | 最終実装に利用・開発・運用の説明と導線を合わせる。 |

各工程では、該当スキルの `../<工程名>/SKILL.md` を読んで判断基準を適用し、工程開始時の状態から差分を特定する。公開 API、戻り値、エラー、処理順、副作用、権限、永続化など利用側から見える契約の変更が必要な候補は理由を記録して保留し、独立した改善を続ける。作り方に選択がある候補では `review-plan` の条件で設計レビューを使う。実装を委任する場合は、その工程の定義と製品固有の実行条件に従う。

変更があればステージして候補を記録し、影響する確認と必要な `review-changes` を終えてから、その工程で変更したファイルだけを明示してコミットする。設計レビュー・実装レビューの担当は `configure-reviews` の保存設定（未設定時は製品の既定担当）に従い、予定した担当全員の完了を確認する。必要なレビューが完了していない工程はコミットせず保留する。コミット直前は並行してブランチやファイルを変えず、hook やエラーで止まって再試行する場合は直前に `ready` で承認済み候補を再照合する。新しい失敗は修正するか該当する変更を戻し、解決できない場合や必要な確認が欠ける場合は依存する後続工程を保留する。

最後に、開始時点からの差分をメインが読み直し、プロジェクトで必須の確認を全体に行う。全工程を一律に繰り返して変更を増やさず、見つかった具体的な問題だけに対応する。報告前に作業ツリーが clean であることを確かめ、未完了・未検証・保留の範囲、各工程の結果とコミット、確認状況、作業ブランチと再開方法を報告する。PR のマージまで依頼された場合は [PR マージの条件](references/pr-merge.md) を確認できた場合だけ進める。

## Antigravity での実行

広く機械的な編集や長い確認は Root と同じ推論レベルの Gemini 4 Hydrogen に任せる。Root のモデル・推論レベルを確認できない場合は委任を開始しない。標準 Orchestrator の handoff 判定と `run_hydrogen.py` の成否判定（`denied_actions` や権限拒否・空応答時は未完了扱い）は [Hydrogen への委任条件](references/hydrogen.md) に従う。スクリプトはこのスキルのディレクトリを基準に実行する。

```bash
python3 -I -S -B scripts/workflow.py start --product antigravity [--cd <dir>] [--steps 1,3] <slug>
python3 -I -S -B scripts/workflow.py resume <実行フォルダ>
```

1. 開始前の探索を Root が行い、`exploration.md` に記録する。既存チェックを実行して基準 JSON を作り、`baseline` で記録する（長い確認は `delegate-verification` を使える）。

   ```bash
   python3 -I -S -B scripts/workflow.py baseline <実行フォルダ> <変更前の確認.json>
   ```

2. 工程ごとに `begin` で開始時の SHA を記録する。一工程につき一つのレビュー可能な candidate とコミットを計画し、広く機械的な変更（多数の呼び出し元の置き換え、ファイルをまたぐ抽出、宣言の大量移動など）を Hydrogen に委任する場合、標準 Orchestrator を使わないときは工程ごとの依頼を `step-<番号>.prompt.md` に書いて `scripts/run_hydrogen.py` に `--role implement` を付けて実行する（小さく簡単な変更は Root が直接行い、工程 5 を委任した場合は移動以外の変更がないことを差分で確かめる）。

   ```bash
   python3 -I -S -B scripts/run_hydrogen.py run --role implement --root-model <選択中のRootモデル> --root-effort <Rootのeffort> --cd <対象リポジトリ> --prompt-file <実行フォルダ>/step-<番号>.prompt.md
   ```

3. Root が差分を読み、今回の変更だけをステージして `candidate` で記録する。変更後の確認結果 JSON は `{"tree": "<候補のツリーID>", "checks": {...}}` の形式で保存する。

4. 変更にレビュー対象が含まれる場合は `review-changes` スキルの手順で `--uncommitted --source-head <工程のstart_head> --candidate-tree <candidate.tree>` を指定して実行し、`/configure-reviews` の保存設定（未設定時は Neon）の担当全員の完了を確認する。candidate 全体を対象にし、`--path` で分割しない。

5. `ready` で検証結果とレビュー実行フォルダを照合し（Hydrogen に委任した工程のみ `--delegated` を付ける）、確認済みのパスだけを明示してコミットし、`resume` で記録を確定する。工程を保留する場合は作業ツリーを clean にして `defer` を使う。

   ```bash
   python3 -I -S -B scripts/workflow.py begin <実行フォルダ> <工程番号> [--check <キー>]
   python3 -I -S -B scripts/workflow.py candidate <実行フォルダ> [--path <変更したパス>]
   python3 -I -S -B scripts/workflow.py ready <実行フォルダ> <工程の確認.json> --review completed --review-record <レビュー実行フォルダ> [--delegated] --note "<採用根拠とレビュー結果>"
   git --literal-pathspecs commit --only -m "<工程名>: <変更内容>" -- <確認済みのパス>...
   python3 -I -S -B scripts/workflow.py resume <実行フォルダ>
   ```

以下はネットワーク・認証・ホーム配下の設定・Git 一時領域へのアクセスが必要なため、サンドボックス外（ホスト）で実行する: `scripts/workflow.py`・`scripts/run_hydrogen.py`
