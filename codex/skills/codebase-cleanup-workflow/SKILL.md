---
name: codebase-cleanup-workflow
description: 設計整合から文書同期までの6工程を、変更前後の検証、差分レビュー、工程ごとのコミットを挟んで実施する。
---

# プロジェクトを工程ごとに整備する

[リファクタリングの共通基準](../../../references/refactoring.md) に従う。このスキルの依頼には、専用作業ブランチの作成と、確認できた工程のローカルコミットを含む。push・PR・マージは別途依頼がある場合に行う。

## 開始と再開

指定された範囲、工程、時間・トークンの上限を使う。範囲がなければ自前のコード・テスト・利用／運用文書を対象とする。`--steps 1,3` は指定した工程だけを元の順序で実行する。

スキルからの相対パス `scripts/workflow.py` を使う。開始時は Git の作業ツリーをきれいに保ち、未コミットの変更がある場合はその変更を保てる別の作業場所を使う。

```bash
python3 -I -S -B <workflow.py> start [--cd <dir>] [--steps 1,3] <slug>
python3 -I -S -B <workflow.py> resume <実行フォルダ>
```

`start` が作ったフォルダに、依頼範囲と設計の根拠、主要経路、検証方法、未探索箇所を `exploration.md` にまとめる。対象プロジェクトと `codex/codebase-cleanup/` 配下の作業ブランチは `progress.json` に記録される。`--resume` では `resume` が示した進捗と探索記録を読み、同じ作業場所・ブランチで未完了の工程から続ける。

## 変更前の確認

メインの Codex が設計文書・代表的な実装・CI を読み、適切な既存チェックを実行する。長い確認は `delegate-verification` に任せてよい。確認結果は実行フォルダの JSON に書く。キーは実行コマンドと条件を識別できる名前とし、変更後も同じ条件なら同じキーを使う。

```json
{
  "unit": {"status": "passed"},
  "integration": {"status": "failed", "failures": ["payments: timeout"]},
  "typecheck": {"status": "unavailable", "reason": "依存が未導入"}
}
```

```bash
python3 -I -S -B <workflow.py> baseline <実行フォルダ> <変更前の確認.json>
```

## 工程

| 工程 | スキル |
| --- | --- |
| 1 | architecture-alignment-refactor |
| 2 | overengineering-refactor |
| 3 | code-structure-refactor |
| 4 | test-suite-refactor |
| 5 | code-order-refactor |
| 6 | docs-align-with-code |

1. 当該スキルの `../<名前>/SKILL.md` をスキルの実体を基準に読み、指定された範囲と探索記録を引き継ぐ。`begin <実行フォルダ> <工程番号>` で工程開始時の SHA を記録する。確認するキーを絞るときは `--check <キー>` を繰り返す。省略時は変更前に記録した確認を使う。保つ契約を変える必要がある候補は保留する。
2. 変更範囲と確認方法を決める。設計の選択が必要なら `plan-review` の条件に従う。機械的に分けられる編集は `delegate-implementation` に任せてよい。worktree を用意できない場合や編集範囲を保証できない場合は、そのスキルの代替手順を使う。決めた工程の役割を越える変更は切り分ける。
3. 差分を読み、今回の変更だけを `git add -- <変更したパス>` でステージする。`candidate` に対象パスを渡し、検証するステージの内容を記録する。変更不要ならパスを省く。影響範囲を確認し、出力されたツリー ID と確認結果を `{"tree":"<候補のツリー ID>","checks":{...}}` の形式で記録する。新しい失敗は修正し、重要な契約が維持されたと確認できない変更は保留する。
4. 差分にレビューで検出できる回帰の余地があれば、工程開始時の SHA を `--base` にして `implementation-review` を使う。工程内で確かめた設計適合の観点は再度レビューを起動する理由にしない。差分を修正したらステージと検証対象を記録し直してから、影響範囲を再確認する。
5. `ready` に検証とレビューの結果を渡す。`--review-record` は `implementation-review` の出力した結果フォルダを指定する。レビューが不要・未実施なら理由を `--note` に書く。新しい失敗、必要な確認の欠落、検証・レビュー対象からの差分があると止まる。委任分を含む場合は `--delegated` を付け、レビューが完了していなければ保留する。

```bash
python3 -I -S -B <workflow.py> begin <実行フォルダ> <工程番号> [--check <キー>]
python3 -I -S -B <workflow.py> candidate <実行フォルダ> [--path <変更したパス>]
python3 -I -S -B <workflow.py> ready <実行フォルダ> <工程の確認.json> --review completed --review-record <レビュー結果フォルダ>
```

`--path` はリポジトリ相対パスで、複数あれば繰り返す。変更不要なら `ready` で結果だけを記録する。変更をコミットする直前に作業ブランチと工程開始時の SHA を確かめ、この作業場所で並行してブランチやファイルを変えない。確認済みのパスを明示してコミットし、`resume` で親コミットとツリーの一致を確かめて進捗に記録する。

```bash
git --literal-pathspecs commit --only -m "<工程名>: <変更内容>" -- <確認済みのパス>...
python3 -I -S -B <workflow.py> resume <実行フォルダ>
```

コミットや hook で止まったら、進捗と差分を確かめ、成功したコミットを重ねて作らない。再試行の直前にも `ready` で照合し、hook などで内容が変わったら新しい候補として記録して確認し直す。工程を保留して先に進める場合は、区別できる範囲で自分の変更を解消し、作業ツリーをきれいにして `defer <実行フォルダ> <理由>` を使う。

## 最終確認

開始時の SHA からの差分とプロジェクトで必要な確認を見直す。対象・変更前後・触れていない範囲・実行不能の確認・工程ごとのコミットと進捗の場所を `japanese-report` で伝える。同じ工程を一律に繰り返して変更を作らない。
