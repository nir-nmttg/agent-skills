---
name: magi-vote
description: "3社のモデルが複数の候補案の前提・妥当性を相互批評・投票して評決し、必要最小限の計画にまとめる。"
disable-model-invocation: true
argument-hint: "[--profile standard|deep] [--from-run <dir>] [--cd <dir>] [--reference <path> ...] [議題]"
allowed-tools: "Bash(python3 -I -S -B *magi-vote/scripts/magi.py *), Read, Grep, Glob, Write(//**/artifacts/magi-vote/claude-code/**), Write(//**/artifacts/magi-planning/claude-code/**), Edit(//**/artifacts/magi-vote/claude-code/**), Edit(//**/artifacts/magi-planning/claude-code/**)"
---

# 3 モデル合議で候補案を相互批評・評決する（MAGI Vote）

3 社のモデル（`CASPER-3`・`BALTHASAR-2`・`MELCHIOR-1`）に課題（`problem.md`）と複数候補案（`candidates.md`）を渡し、前提・変更要否を含めた相互批評と多数決（`APPROVE` / `CONDITIONAL` / `REJECT` ＋推奨案選択）を行わせて必要最小限の最終計画にまとめる。**プロファイルは単体実行時の既定が `standard`（Opus・Neon・Astra）、`--profile deep` で `deep`（Fable・Carbon・Astra）**を使う。**`--from-run` 指定時は `--profile` を省略すると引き継ぎ元のプロファイルを継承し、`--profile` 明示で変更できる**。**3 ユニットすべてが揃うことを必須（3/3 厳格）**とし、1 体でも欠ける場合は停止する。

## 3 つの入口

1. **直前の `magi-planning` からの引き継ぎ**: `--from-run <planning実行フォルダ>` を指定し、完了済み（3/3）の 3 案を匿名化（`候補案 A` / `B` / `C`）したうえでブラインド相互批評・投票を行う（ユーザーの追加決定があれば `problem.md` に事実のみ反映可）。`run.json` の `candidate_map`（どの案がどのユニット由来か）は資料・プロンプトに含めず、批評中は秘匿する。
2. **手元の候補案の直接審判**: すでに比較対象がある場合、`problem.md` と `candidates.md` を作成して 1 ラウンドの相互批評・投票を実行する。`problem.md` には依頼の原文を引用し、**目的**・**提案された手段**・**確定制約（承認済み事項・明示された必須指定・既存契約）**・**未確認事項**を分けて書き（固定と明言されていない手段は確定制約に入れず、不明な意図は推測で確定しない）、根拠となるコード・仕様は `--reference` で共有する。
3. **まだ候補案がないゼロベース依頼**: まず `magi-planning`（`planning` ラウンド）を実行して 3/3 完了させ、その結果を `--from-run` で引き継いで `vote` ラウンドを実行する（`--profile` が指定されていれば `planning` に同じ値を渡し、`vote` 側では省略して継承させる）。

## 進め方

1. **入力・前提確認（3/3 必須）**: 実行準備で推論を行わずに外部 CLI のログイン状態と `agy models` の対象モデル（`standard` は Neon、`deep` は Carbon）実在を確認し（Claude・Codex のモデル権限は実行時に検証）、欠損時は停止してログイン手順を案内する。`--from-run` 時は引き継ぎ元が 3/3 完了済みであることも検証する。
2. **3 ユニット並列実行と欠損時の再試行**: 選択したプロファイルの 3 ユニットを並列起動し、失敗ユニットがあれば同じ実行フォルダで失敗分だけを再実行する。3/3 揃うまで評決を確定しない（別プロファイルへの自動切替は行わない）。
3. **評決統合と実コード照合（このターンで停止）**: 3 ユニットの投票結果、`run.json` の `candidate_map`（引き継ぎ時。クロスプロファイル時は `from_profile` と審判側 `profile` を区別して記載）、実コードを照合し、採否は得票数ではなく実コードと仕様の根拠で決める。
   - **評決と最小構成の整理**: コードで確かめられない目的・事業判断・選好や、推奨案の 1:1:1 分裂・過半数 `REJECT`・`CONDITIONAL` の必須修正条件の非両立は、無理に 1 案へ決め打ちせずユーザー確認事項として提示する（全案否決時は「変更自体が不要」か「全候補の欠陥」かを区別し、変更不要の根拠も実コードで確認する）。採択案は目的と確定制約を満たす最小構成に整理して根拠のない過剰要素を外し、既存の公開契約・互換性・権限/安全境界・データ保護・障害復旧は実コードや契約で不要と示せる場合を除き維持する。手段の必須性が未確認のまま依頼と異なる方針を推す場合は、依頼手段に沿った最小案も併記する。
   - **出力構成**: 次の 4 項目を提示して**このターンで停止する（コード変更には進まない）**。
     - **評決集計（`APPROVE` / `CONDITIONAL` / `REJECT` と推奨案得票）**: ユニット別評決・推奨案・`candidate_map` 復元結果（引き継ぎ時）
     - **各案への批評と採用条件**: 候補案ごとの強み・致命的欠陥・採択に必要な追加や削減の条件
     - **マイノリティレポート（少数派・反対票の根拠と採否）**: 少数派・反対・条件付き指摘の妥当性と採否根拠（安全・データ損失・復旧に関わる指摘は不採用でも残す）
     - **最終実装計画と確認事項**: 必要最小限の実装ステップ・検証計画（変更不要時は根拠と利用手順、採択保留時は未解決の論点、外した主な過剰要素があればその理由）とユーザー確認事項

## Claude Code での実行

プロファイルは単体時既定が `standard`（`opus`=`opus-reviewer`［`claude-opus-5-6`］、`astra`=Codex CLI、`neon`=`agy` CLI）、`--profile deep` で `deep`（`fable`=`fable-planner`［`claude-fable-5-2`］、`astra`=Codex CLI、`carbon`=`agy` CLI）を使う。`--from-run` 指定時は `--profile` を省略すると引き継ぎ元のプロファイルを継承するため、明示指定がない限り `--profile` を補わない。

入口に応じて次のいずれかで入力を固定する（ゼロベース時は先に `planning` で 3/3 完了フォルダを作り、下の `--from-run` へ渡す。`--profile` が指定されていれば `planning` に同じ値を渡し、`vote` 側では省略して継承させる）。

```bash
# 1. 直前の magi-planning からの引き継ぎ（3 案を匿名化。--profile 省略時は引き継ぎ元を継承）
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" exec --product claude-code vote <slug> --from-run <planning実行フォルダ> [--profile <プロファイル>] [--cd <dir>] [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}" --prepare-only

# 2. 手元の候補案を直接審判（対象 checkout 外の /tmp/<slug>-problem.md 等に用意するか、片方のみ標準入力 - または段階実行）
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" exec --product claude-code vote <slug> [--profile <プロファイル>] --problem-file <課題ファイル> --candidates-file <候補ファイル> [--cd <dir>] [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}" --prepare-only

# 3. 段階実行（単体時は new-run 後に problem.md / candidates.md を編集。--from-run 時は candidates.md を編集せず problem.md のみ確認・編集してから prepare）
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" new-run --product claude-code vote <slug> [--profile <プロファイル>] [--from-run <planning実行フォルダ>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}"
```

`prepare` の出力でプロファイル・各ユニットの `effective_effort`・プロンプトパスを確認し、同じターンでネイティブ担当 1 体と外部 CLI 2 体を並列起動する。
- ネイティブ担当（`standard` は `opus`→`opus-reviewer`、`deep` は `fable`→`fable-planner`）: Agent ツールの `subagent_type` に対応するサブエージェントを指定し、`model` 引数は省略し、`effort` には `prepare` が出力した該当ユニットの `effective_effort` を渡して `<実行フォルダ>/prompt-<unit>.md` の絶対パスを渡す（`candidate_map` や出自は渡さない）。完了後に `record` で記録する（`record` の `--effort` には Root の `${CLAUDE_EFFORT}` を渡す）。
- 外部 CLI 2 体（`standard` は `astra`・`neon`、`deep` は `astra`・`carbon`）: 下の `run` を実行する（一部失敗時は未完了のみ再試行）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" run <実行フォルダ> [--only <ユニット>] --effort "${CLAUDE_EFFORT}" [--timeout <秒>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" record <実行フォルダ> <ネイティブ担当> --answer-file - --effort "${CLAUDE_EFFORT}"
```

失敗を記録する場合は `record <実行フォルダ> <ネイティブ担当> --failed --reason "<理由>" --effort "${CLAUDE_EFFORT}"` を使う。`status.json` で選択プロファイルの 3/3 完了を確認後、外部 CLI 2 体の `<unit>/answer.md`・（引き継ぎ時は `<実行フォルダ>/run.json` の `candidate_map`）を確認して評決を集計し、実コードと照合した統合計画を返してこのターンで停止する。
