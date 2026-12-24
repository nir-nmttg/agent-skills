---
name: magi-planning
description: "3社のモデルが独立に実装計画を立案し、合意・分岐・少数意見を統合して返す。"
disable-model-invocation: true
---

# 3 モデル合議で実装計画を立案する（MAGI Planning）

3 社のモデル（`CASPER-3`・`BALTHASAR-2`・`MELCHIOR-1`）に同じ課題と根拠資料を渡し、各々の視点から独立に実装計画を立案させて統合する。**プロファイルは既定で `standard`（Opus・Neon・Astra）、`--profile deep` 指定時は `deep`（Fable・Carbon・Astra）**を使う。**3 ユニットすべてが揃うことを必須（3/3 厳格）**とし、いずれかが未導入・未ログイン・取得失敗した場合は代替や縮退実行を行わず停止する。

1. **調査と中立な課題整理**: 対象のコードや仕様を調べ、特定の 1 案へ誘導しない中立な `problem.md`（既存の粗い候補群を参考材料として渡す場合のみ任意で `candidates.md`）を作成する。根拠となるファイルは `--reference` で共有範囲に含める。
2. **事前確認と入力固定（3/3 必須）**: 実行準備で推論を行わずに外部 CLI のログイン状態と `agy models` の対象モデル（`standard` は Neon、`deep` は Carbon）実在を確認し（Claude・Codex のモデル権限は実行時に検証）、1 体でも利用不可ならその場で停止して不足ユニットとログイン手順を案内する。通過時のみ `materials/` とユニット別の `prompt-*.md`（共通 `context_sha256`）を固定する。
3. **3 ユニット並列実行と欠損時の再試行**: 選択したプロファイルの 3 ユニットを並列で起動する。一部が失敗・未完了になった場合は、同じ実行フォルダに対して失敗ユニットのみを再実行し、3/3 すべてが `completed` になるまで統合に進まない（別プロファイルへの自動切替は行わない）。
4. **実コード照合と最終統合（このターンで停止）**: 3 ユニットの回答を実際のコード・設定・制約と照合し、冒頭に結論の要約（推奨方針と確認事項の有無）を示したうえで、次の 4 項目に整理して提示し**このターンで停止する（コード変更には進まない）**。複数案の比較には表、構成・処理フロー・依存関係や分岐の整理には図（Mermaid やテキスト図など表示環境に適した形式）を適宜用い、全体像と判断軸が一目で追えるようにまとめる。確認できた事実と推測・未確認事項は区別し、末尾に実行フォルダのパスを添える。
   - **合意事項**: 3 ユニットすべてが一致した方針・前提と根拠
   - **分岐点の比較と推奨**: 意見や成立条件が割れた設計判断ごとの比較と採用推奨案
   - **マイノリティレポート（少数意見の採否と根拠）**: 1〜2 ユニットのみが挙げた指摘・リスク・別解の採否判断（安全・データ損失・復旧に関わる指摘は不採用でも残す）
   - **最終実装計画と確認事項**: 実装ステップ・検証計画・ユーザーへ確認すべき仕様判断

## Antigravity での実行

プロファイル既定の `standard` では `astra`（Codex CLI）・`neon`（`agy` CLI）・`opus`（Claude Code CLI）、`--profile deep` では `astra`（Codex CLI）・`carbon`（`agy` CLI）・`fable`（Claude Code CLI）の 3 体を外部 CLI で並列実行する。`--effort <Rootの推論レベル>` と `--root-model <Rootのモデル名>` を必ず指定し、事前確認（3/3 必須）で 1 体でも未ログイン・不在ならエラー停止するため認証後に再実行する。

通常は `exec` で実行フォルダ作成・3/3 事前確認・入力固定・3 CLI 並列実行までを 1 コマンドで完走する（事前確認のみ時は `--prepare-only`、課題・候補は対象 checkout 外の一時ファイル `/tmp/<slug>-problem.md` 等を用意して `--problem-file <課題ファイル>` / `--candidates-file <候補ファイル>` で渡す）。

```bash
agent-skills magi --product antigravity exec planning <slug> [--profile <プロファイル>] --problem-file <課題ファイル> [--candidates-file <候補ファイル>] [--cd <dir>] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>] [--prepare-only]
```

段階実行（`new-run` 後に `problem.md` 等を編集して `prepare`）・一部失敗時の再試行（同じ `<実行フォルダ>` に対して未完了ユニットのみ実行）は次を使う。

```bash
agent-skills magi --product antigravity new-run planning <slug> [--profile <プロファイル>] --root-model <Rootのモデル名>
agent-skills magi --product antigravity prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>] --effort <Rootの推論レベル> --root-model <Rootのモデル名>
agent-skills magi --product antigravity run <実行フォルダ> [--only <ユニット>] --effort <Rootの推論レベル> --root-model <Rootのモデル名> [--timeout <秒>]
```

`status.json` で選択プロファイルの 3/3 すべてが `completed` になったら各ユニットの `<unit>/answer.md` を読み取り、実コードと照合した統合結果を返してこのターンで停止する。

以下はネットワーク・認証・ホーム配下の設定・Git 一時領域へのアクセスが必要なため、サンドボックス外（ホスト）で実行する: `agent-skills magi`
