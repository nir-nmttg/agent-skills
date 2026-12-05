---
name: codebase-cleanup-workflow
description: "設計整合から文書同期までの6工程を、変更前後の確認と差分レビュー、工程ごとのコミットを挟んで進める。"
disable-model-invocation: true
---

# プロジェクトを工程ごとに整備する

共通の [リファクタリング基準](references/refactoring.md) を最初に読み、全工程で適用する。この依頼には専用作業ブランチの作成と、改善できた工程のローカルコミットを含む。push・PR・マージは依頼に含まれる場合だけ行う。範囲が指定されなければ、プロジェクトが所有するコード、テスト、利用・開発・運用文書を対象にする。生成物、依存パッケージ、外部から取り込んだコードは除外する。指摘だけを求められた場合は変更せず、提案を返す。

対象範囲、工程、時間やトークンの上限を計画に反映する。`--steps` があれば指定された工程だけを元の順番で進める。開始前の設計根拠、主要経路、確認方法、探索済み・未探索の範囲を記録し、関連する確認の結果を基準として残す。変更後も同じ条件の影響範囲を確かめ、失敗や実行できなかった項目を区別する。

| 順序 | 工程 | 目的 |
| --- | --- | --- |
| 1 | `architecture-alignment-refactor` | 現在の設計方針に沿う形へ戻し、後続が守る責務や依存の境界をはっきりさせる。 |
| 2 | `overengineering-refactor` | 不要なコードや要件に対して過剰な抽象化・汎用化・防御処理を取り除く。 |
| 3 | `code-structure-refactor` | 方針と責務の境界を保ち、重複や責務の混在、過度な分割を整理する。 |
| 4 | `test-suite-refactor` | 実装の構造が落ち着いてから、検出力を保ってテストの重複や実装詳細への依存を整理する。 |
| 5 | `code-order-refactor` | 実装・テストの抽出や統合後に、ファイル内の宣言を読みやすい順に並べる。 |
| 6 | `docs-align-with-code` | 最終実装に利用・開発・運用の説明と導線を合わせる。 |

各工程では、その工程の定義を読んで判断基準を適用し、工程開始時の状態から差分を特定する。公開 API、戻り値、エラー、処理順、副作用、権限、永続化など利用側から見える契約の変更が必要な候補は理由を記録して保留し、独立した改善を続ける。作り方に選択がある候補では `plan-review` の条件で設計レビューを使う。実装を委任する場合は、その工程の定義と製品固有の実行条件に従う。

変更があれば影響する確認を行い、必要な差分レビューを終えてから、その工程で変更したファイルだけを明示してコミットする。新しい失敗は修正するか該当する変更を戻し、解決できない場合や必要な確認が欠ける場合は依存する後続工程を保留する。同じ入力と条件で成功した確認は再利用し、影響箇所が変わればやり直す。工程ごとに進捗、レビュー、確認結果、コミットを記録する。

最後に、開始時点からの差分をメインが読み直し、プロジェクトで必須の確認を全体に行う。全工程を一律に繰り返して変更を増やさず、見つかった具体的な問題だけに対応する。未完了・未検証・保留の範囲、各工程の結果、確認状況、作業場所と再開方法を報告する。

## Antigravityでの開始・再開と進捗記録

選択中の Rootが各工程の証拠を集め、候補を採用するか決める。採用した候補の編集と工程の確認は Gemini 4 Hydrogen に任せ、Rootと同じ推論レベルを指定する。変更がある工程は`neon`・`opus`・`sol` の3人による実装レビューを通した後、工程単位でコミットする。

CLIの現在の会話で `/model` と `/effort` を確認し、選択中の Root モデルとその推論レベルを記録する。標準OrchestratorでPlanner が選択中の Root、Executor が Hydrogen で、両方の推論レベルが一致すると確かめられる場合は、既存のhandoffに各工程のHydrogen編集・確認を任せる。この場合は別の `agy` やrunnerを起動しない。CLI v1.5.14以降は `/model` のOrchestrator行からTabでExecutorとeffortを確認できる。アプリでは Model selector と Settings > Models > Orchestrator Settings を確認する。標準 Orchestrator を使わない Rootでは `run_hydrogen.py` が `agy models` の完全variantを検査し、`init.model` と完了statusも照合する。モデル、effort、ログイン状態を確認できない場合は推測せず、Hydrogen委任の未完了として記録する。Rootが続ける場合はRootによる代行と明記する。

```bash
python3 -I -S -B <このスキル>/scripts/workflow.py start --client antigravity [--cd <dir>] [--steps 1,3] <slug>
python3 -I -S -B <このスキル>/scripts/workflow.py --resume <実行フォルダ>
```

`start` が返した実行フォルダの `progress.json` を確認する。依頼範囲、行う工程、時間やトークンの上限、設計根拠、主要経路、確認方法、探索済み・未探索の範囲を `exploration.md` に記録する。対象リポジトリは開始前にクリーンにする。工程は元の順序で進み、`--steps` は1〜6の番号をカンマ区切りで指定する。`--resume` は同じリポジトリ、作業ブランチ、進捗記録を使い、完了済み工程を繰り返さない。

## 変更前の確認

Rootが設計文書、代表的な実装、主要経路、既存チェックを調べる。長い確認は delegate-verification に任せられる。確認結果は実行フォルダのJSONに記録し、コマンドと条件ごとの結果を変更後にも照合する。

```json
{
  "unit": {"status": "passed"},
  "integration": {"status": "failed", "failures": ["payments: timeout"]},
  "typecheck": {"status": "unavailable", "reason": "依存が未導入"}
}
```

```bash
python3 -I -S -B <このスキル>/scripts/workflow.py baseline <実行フォルダ> <変更前の確認.json>
```

## 工程ごとの判断・実装・レビュー

1. `SKILL.md` の工程順に、該当スキルの基準を読み直す。`begin` で工程開始時のSHAと確認項目を記録する。

   ```bash
   python3 -I -S -B <このスキル>/scripts/workflow.py begin <実行フォルダ> <工程番号>
   ```
2. Rootがコードや資料を読み、候補ごとに根拠の場所、現在の動作、改善内容を確認して採用・不採用を決める。採用理由と不採用の理由を `progress.json` の工程 `note` に残す。作り方に選択があれば plan-review の条件に従う。設計レビューを行う工程は `new-run plan-review <slug> --team carbon --team fable --team astra` を使う。
3. 一工程につき一つのレビュー可能なcandidateとコミットを計画する。変更範囲が大きすぎる場合は、編集前にまとまりのよい小さな候補へ範囲を絞るか、既存の別工程・別runへ作業を分ける。複数candidateや複数コミットを一工程の進捗に追加しない。採用した変更だけをHydrogenに依頼し、短い編集や短いテストも同じRoot effortを使う。指示に工程範囲、完了条件、担当ファイル、確認方法を書く。Hydrogenには工程の役割を越えた変更をさせない。標準Orchestratorを使わない場合は工程ごとの依頼を `step-<番号>.prompt.md` に書いてrunnerへ渡す。

   ```bash
   python3 -I -S -B <このスキル>/scripts/run_hydrogen.py run --root-model <選択中のRootモデル> --root-effort <Rootのeffort> --cd <対象リポジトリ> --prompt-file <実行フォルダ>/step-<番号>.prompt.md
   ```
4. Rootが差分を読み、今回の変更だけをステージする。`candidate` に工程の変更パスをすべて渡し、進捗に保存された `candidate.tree` と `candidate.paths` を確認する。変更後の確認結果JSONは次の形式で `tree` を候補のツリーIDに一致させる。

   ```json
   {"tree": "<候補のツリーID>", "checks": {"unit": {"status": "passed"}}}
   ```

5. 一つのcandidateに対して、一つの実装レビューrunで`neon`・`opus`・`sol` の3人を実行する。レビューには一つのSHA-256入力を渡し、`candidate.tree` と工程開始時の `start_head` を指定する。レビューは必ずcandidate全体を対象にし、`--path`で部分に分割しない。statusは各review runの `status.json` に保存され、`ready`でその一つを指定する。3人の結果、入力ハッシュ、source repository/head、diff base、candidate tree、candidate filesがすべて工程記録に一致する場合だけ通る。Root自身の確認は3人の一人として数えない。

   ```bash
   python3 -I -S -B <implementation-reviewの実体>/scripts/review.py new-run implementation-review step-<工程番号> --team neon --team opus --team sol
   python3 -I -S -B <implementation-reviewの実体>/scripts/review.py prepare <レビュー実行フォルダ> --cd <対象リポジトリ> --uncommitted --source-head <工程のstart_head> --candidate-tree <candidate.tree>
   python3 -I -S -B <implementation-reviewの実体>/scripts/review.py run <レビュー実行フォルダ> --effort <Rootの推論レベル>
   ```

   `<レビュー実行フォルダ>/status.json` を保存する。指摘を修正してcandidateが変わった場合、前の記録は使えないので最終candidateのtree/HEADで新しいレビューrunを作り直す。`--team` で固定した3人のうち一人でも未完了・失敗ならコミットせず、同じcandidateのrunを再開する。必要なら `run --only <未完了の担当>` に絞り、その時点での欠員だけを起動する。

6. `ready` で変更後の検証結果とレビュー記録を照合する。必要な確認が欠ける、新しい失敗がある、レビュー対象tree/pathがcandidate全体と一致しないときはコミットを保留する。変更不要の工程は確認結果と根拠を記録し、コミットしない。

   ```bash
   python3 -I -S -B <このスキル>/scripts/workflow.py candidate <実行フォルダ> --path <変更したパス> [--path <変更したパス> ...]
   python3 -I -S -B <このスキル>/scripts/workflow.py ready <実行フォルダ> <工程の確認.json> --review completed --review-record <レビュー実行フォルダ>/status.json --delegated --note "<採用根拠とレビュー結果>"
   ```

7. 確認・レビュー済みのパスだけを工程名付きでコミットする。`--resume` で親コミットとツリーが一致することを確認し、次の工程へ進む。

   ```bash
   git --literal-pathspecs commit --only -m "<工程名>: <変更内容>" -- <確認済みのパス>...
   python3 -I -S -B <このスキル>/scripts/workflow.py --resume <実行フォルダ>
   ```

コミットやhookで止まったら、進捗と差分を確かめ、成功したコミットを重ねて作らない。`--resume` 時は現在のブランチと工程開始時のSHAからの差分を照合し、進行中のHydrogen変更をRootが読み直す。未完了の変更は同じ作業場所・作業ブランチと実行フォルダで続けるか保留にし、完了済み工程を再実行しない。最後に開始時点からの差分、必要な確認、レビュー記録を見直し、未完了・未検証・保留の範囲を報告する。
