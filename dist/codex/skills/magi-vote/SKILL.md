---
name: magi-vote
description: "3社のモデルが複数の候補案の前提・妥当性を相互批評・投票して評決し、必要最小限の計画にまとめる。"
---

# 3 モデル合議で候補案を相互批評・評決する（MAGI Vote）

3 つの視点（`MELCHIOR-1`・`BALTHASAR-2`・`CASPER-3`）を担う 3 モデルに課題（`problem.md`）と複数候補案（`candidates.md`）を渡し、前提・変更要否を含めて相互批評させる。多数決の結果を示し、根拠と採用条件を照合して最終計画をまとめる。

単体実行で既定の `standard` は Astra・Neon・Opus、`--profile deep` は Astra・Carbon・Fable を使う。1 社を利用枠不足等で欠席（`--absent`）させる場合は、残り 2 社の控えモデル（OpenAI: `sol`、Google: `neon` / `carbon`、Anthropic: `opus` / `fable` のうち該当する 2 候補）からユーザーが選んだ 1 体を代理出席（`--substitute`）させ、欠席席の重点レンズを引き継いで 3 モデル・3 視点を維持する。**`--from-run` 指定時は `--profile`・`--absent`・`--substitute` を省略すると引き継ぎ元の設定を継承し、`--profile` 明示で変更、`--absent none` で通常 3 社構成へ戻せる**。

## 3 つの入口

1. **直前の `magi-planning` からの引き継ぎ**: `--from-run <planning実行フォルダ>` を指定し、完了済み（3/3）の 3 案を匿名化（`候補案 A` / `B` / `C`）したうえでブラインド相互批評・投票を行う（ユーザーの追加決定があれば `problem.md` に事実のみ反映可）。`run.json` の `candidate_map`（どの案がどのユニット由来か）は資料・プロンプトに含めず、批評中は秘匿する。
2. **手元の候補案の直接審判**: すでに比較対象がある場合、`problem.md` と `candidates.md` を作成して 1 ラウンドの相互批評・投票を実行する。`problem.md` には依頼の原文を引用し、**目的**・**提案された手段**・**確定制約（承認済み事項・明示された必須指定・既存契約）**・**未確認事項**を分けて書き（固定と明言されていない手段は確定制約に入れず、不明な意図は推測で確定しない）、根拠となるコード・仕様は `--reference` で共有する。
3. **候補案がない場合**　ユーザーが明示指定した `magi-vote` の一部として、同じ製品の `../magi-planning/SKILL.md` を読み、候補作成の手順に従う。プロファイルと欠席・代理の指定を計画時に渡し、3 案が揃った実行フォルダを 1 の手順で引き継ぐ。

## 進め方

1. **入力の準備**　`--from-run` では計画の 3/3 完了を確認する。計画で `--scope` を使った場合は固定資料を引き継ぎ、新規資料だけを `--reference` で追加する。省略した計画では元の参照パスを読み直すため、内容の変更を確認する。共有可否が不明な場合は `exec --prepare-only` で評決用の資料と共有先を確認し、担当の起動前にユーザーに確認する。
   - 代理が未確定の場合（欠席社のみ指定、プロファイル変更で代理が通常構成と重複）は、有効な 2 候補と選んだ会社の利用枠を 2 体分消費することを伝え、ユーザーに選んでもらう。引き継ぎ時は `--absent none` で通常の 3 社構成に戻すこともできる。
2. **並列実行**　3 者の認証とモデルの事前確認後、入力を固定して並列起動する。失敗時は理由を伝えて停止する。回復後に同じ資料で未完了分だけを再試行するか、1 社欠席なら代理を選んで同じ入力・プロファイルで新規実行するか（引き継ぎ時は今回の `problem.md` と追加の `--reference` を再指定）をユーザーに確認する。2 社以上が使えない場合は回復を待つ。開始後に資料を変える場合は新規実行する。
3. **評決の統合**　3 者全員が `completed` になったら投票を集計する。引き継ぎ時は `run.json` の `candidate_map` で提案元を復元し、プロファイル変更時は `from_profile` と `profile` を区別する。各案の根拠を固定資料・実コード・仕様と照合し、得票結果と根拠に基づく推奨を区別して示す。
   - **評決と最小構成の整理**: コードで確かめられない目的・事業判断・選好や、推奨案の 1:1:1 分裂・過半数 `REJECT`・`CONDITIONAL` の必須修正条件の非両立は、無理に 1 案へ決め打ちせずユーザー確認事項として提示する（全案否決時は「変更自体が不要」か「全候補の欠陥」かを区別し、変更不要の根拠も実コードで確認する）。採択案は目的と確定制約を満たす最小構成に整理して根拠のない過剰要素を外し、既存の公開契約・互換性・権限/安全境界・データ保護・障害復旧は実コードや契約で不要と示せる場合を除き維持する。手段の必須性が未確認のまま依頼と異なる方針を推す場合は、依頼手段に沿った最小案も併記する。
   - **出力構成**: 次の 4 項目を提示して**このターンで停止する（コード変更には進まない）**。
     - **評決集計（`APPROVE` / `CONDITIONAL` / `REJECT` と推奨案得票）**: 代理出席時は冒頭に「2 社・3 モデル構成（欠席社と代理モデル）」を明記したうえで、ユニット別評決・推奨案・`candidate_map` 復元結果（引き継ぎ時）
     - **各案への批評と採用条件**: 候補案ごとの強み・致命的欠陥・採択に必要な追加や削減の条件
     - **マイノリティレポート（少数派・反対票の根拠と採否）**: 少数派・反対・条件付き指摘の妥当性と採否根拠（安全・データ損失・復旧に関わる指摘は不採用でも残す）
     - **最終実装計画と確認事項**: 必要最小限の実装ステップ・検証計画（変更不要時は根拠と利用手順、採択保留時は未解決の論点、外した主な過剰要素があればその理由）とユーザー確認事項

## Codex での実行

OpenAI 系ユニット（`astra`=`astra-reviewer`［`gpt-6.3-astra`］、`sol`=`sol-planner`［`gpt-6.2-sol`］）はサブエージェント、他社ユニット（`neon`・`carbon`=`agy` CLI、`opus`・`fable`=Claude Code CLI）は外部 CLI で実行する。1 社欠席時は `--absent <欠席社> --substitute <代理ユニット>` を指定する。`--from-run` 指定時は `--profile`・`--absent`・`--substitute` を省略すると引き継ぎ元の設定を継承する（通常 3 社構成へ戻すときは `--absent none`）。

入口に応じて次のいずれかで入力を固定する（候補作成から始める場合は `magi-planning` の完了フォルダを `--from-run` へ渡す。手元の候補案を直接渡す場合は対象 checkout 外の一時ファイル `/tmp/<slug>-problem.md`・`/tmp/<slug>-candidates.md` 等を用意する）。

```bash
agent-skills magi --product codex exec vote <slug> --from-run <planning実行フォルダ> [--profile <プロファイル>] [--absent <欠席社またはnone>] [--substitute <代理ユニット>] [--cd <dir>] [--reference <参照ファイル>] [--effort <level>] --prepare-only
agent-skills magi --product codex exec vote <slug> [--profile <プロファイル>] [--absent <欠席社>] [--substitute <代理ユニット>] --problem-file <課題ファイル> --candidates-file <候補ファイル> [--cd <dir>] [--reference <参照ファイル>] [--effort <level>] --prepare-only
agent-skills magi --product codex new-run vote <slug> [--profile <プロファイル>] [--absent <欠席社またはnone>] [--substitute <代理ユニット>] [--from-run <planning実行フォルダ>]
agent-skills magi --product codex prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>] [--effort <level>]
```

`prepare` の出力で各ユニットの `provider`・`effective_effort`・プロンプトパスを確認し、同じターンでネイティブ担当（`provider=agent` の全ユニット、0〜2 体）と外部 CLI 担当（1〜3 体）を並列起動する。
- ネイティブ担当（`astra`→`astra-reviewer`、`sol`→`sol-planner`）: 該当する各ユニットについて対応するサブエージェントに `<実行フォルダ>/prompt-<unit>.md` の絶対パスを渡し、`model` は変更せず、`reasoning_effort` には `prepare` が出力した該当ユニットの `effective_effort` を指定する（`candidate_map` や出自は渡さない）。完了後に各ユニットを `record` で記録する（`record` の `--effort` には Root の推論レベルを渡す）。
- 外部 CLI 担当: 下の `run` を実行する（一部失敗時は未完了のみ再試行）。

```bash
agent-skills magi --product codex run <実行フォルダ> [--only <ユニット>] [--effort <level>] [--timeout <秒>]
agent-skills magi --product codex record <実行フォルダ> <ネイティブ担当> [--answer-file <回答ファイル>] [--effort <level>]
```

失敗を記録する場合は `record <実行フォルダ> <ネイティブ担当> --failed --reason "<理由>"` を使う。`status.json` で選択構成の 3/3 完了を確認後、外部 CLI 担当の `<unit>/answer.md`・（引き継ぎ時は `<実行フォルダ>/run.json` の `candidate_map`）を確認して評決を集計し、実コードと照合した統合計画を返してこのターンで停止する。

以下はネットワーク・認証・ホーム配下の設定・Git 一時領域へのアクセスが必要なため、サンドボックス外（ホスト）で実行する: `agent-skills magi`
