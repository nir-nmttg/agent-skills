---
name: magi-planning
description: "Fable・Carbon・Astra の3モデルが独立に実装計画を立案し、合意・分岐・少数意見を統合して返す。"
disable-model-invocation: true
argument-hint: "[--cd <dir>] [--reference <path> ...] [計画対象の説明]"
allowed-tools: "Bash(python3 -I -S -B *magi-planning/scripts/magi.py *), Read, Grep, Glob, Write(//**/artifacts/magi-planning/claude-code/**), Edit(//**/artifacts/magi-planning/claude-code/**)"
---

# 3 モデル合議で実装計画を立案する（MAGI Planning）

Fable（`CASPER-3`）・Carbon（`BALTHASAR-2`）・Astra（`MELCHIOR-1`）の 3 ユニットに同じ課題と根拠資料を渡し、各々の視点から独立に実装計画を立案させて統合する。**3 ユニットすべてが揃うことを必須（3/3 厳格）**とし、いずれかが未導入・未ログイン・取得失敗した場合は代替や縮退実行を行わず停止する。

1. **調査と中立な課題整理**: 対象のコードや仕様を調べ、特定の 1 案へ誘導しない中立な `problem.md`（既存の粗い候補群を比べたい場合のみ任意で `candidates.md`）を作成する。根拠となるファイルは `--reference` で共有範囲に含める。
2. **事前確認と入力固定（3/3 必須）**: 実行準備で推論を行わずに外部 CLI のログイン状態と `agy models` の Carbon 実在を確認し（Claude・Codex のモデル権限は実行時に検証）、1 体でも利用不可ならその場で停止して不足ユニットとログイン手順を案内する。通過時のみ `materials/` とユニット別の `prompt-*.md`（共通 `context_sha256`）を固定する。
3. **3 ユニット並列実行と欠損時の再試行**: Fable・Carbon・Astra を並列で起動する。一部が失敗・未完了になった場合は、同じ実行フォルダに対して失敗ユニットのみを再実行し、3/3 すべてが `completed` になるまで統合に進まない。
4. **実コード照合と最終統合（このターンで停止）**: 3 ユニットの回答を実際のコード・設定・制約と照合し、次の 4 項目をまとめて提示して**このターンで停止する（コード変更には進まない）**。
   - **合意事項**: 3 ユニットが一致して推奨・前提とした方針と根拠
   - **分岐点の比較と推奨**: 意見が割れた設計判断ごとの比較と採用推奨案
   - **マイノリティレポート（単独指摘の採否と根拠）**: 1〜2 ユニットのみが指摘した盲点・リスク・別解の採否判断
   - **最終実装計画と確認事項**: 実装ステップ・検証計画・ユーザーへ確認すべき仕様判断

## Claude Code での実行

`fable` は固定サブエージェント `fable-planner`（`claude-fable-5-2`、既定推論レベル `high`）、`astra` は Codex CLI、`carbon` は `agy` CLI で実行する。事前確認（3/3 必須）で 1 体でも未ログイン・不在ならエラー停止するため、指示に従ってログイン後に再実行する。

対象 checkout 外の一時ファイル（`/tmp/<slug>-problem.md` 等）で `--problem-file <課題ファイル>`（任意で `--candidates-file <候補ファイル>`、標準入力 `-` は片方のみ可）を渡し、`exec --prepare-only` で作成・事前確認・入力固定を 1 コマンドで行える（実行フォルダのファイルを直接編集する場合は下の段階実行を使う）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" exec --product claude-code planning <slug> --problem-file <課題ファイル> [--candidates-file <候補ファイル>] [--cd <dir>] [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}" --prepare-only
```

段階実行では `new-run` が出力した実行フォルダの `problem.md`（必要に応じて `candidates.md`）を編集してから `prepare` を実行する。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" new-run --product claude-code planning <slug>
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}"
```

`prepare` の出力で各ユニットの `effective_effort` とプロンプトパスを確認し、同じターンで `fable-planner` と外部 CLI 2 体（`astra`・`carbon`）を並列起動する。
- `fable`: Agent ツールの `subagent_type` に `fable-planner` を指定し、`model` 引数は省略し、`effort` には `prepare` が出力した `fable` の `effective_effort` を渡して `<実行フォルダ>/prompt-fable.md` の絶対パスを渡す。完了後に `record` で記録する。
- `astra`・`carbon`: 下の `run` を実行する（一部失敗時は `--only <ユニット>` またはそのまま `run` で未完了のみ再試行）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" run <実行フォルダ> [--only <ユニット>] --effort "${CLAUDE_EFFORT}" [--timeout <秒>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" record <実行フォルダ> fable --answer-file - --effort "${CLAUDE_EFFORT}"
```

失敗を記録する場合は `record <実行フォルダ> fable --failed --reason "<理由>" --effort "${CLAUDE_EFFORT}"` を使う。3/3 すべてが `completed` になったら `astra/answer.md` と `carbon/answer.md` を Read し、`fable-planner` の返答・実コードと照合して統合結果を返してこのターンで停止する。
