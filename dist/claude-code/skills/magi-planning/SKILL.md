---
name: magi-planning
description: "3社のモデルが依頼の前提と必要性を検証して独立に計画を立案し、必要最小限の設計に統合して返す。"
disable-model-invocation: true
argument-hint: "[--profile standard|deep] [--absent codex|claude|agy --substitute <unit>] [--cd <dir>] [--reference <path> ...] [計画対象の説明]"
allowed-tools: "Bash(python3 -I -S -B *magi-planning/scripts/magi.py *), Read, Grep, Glob, Write(//**/artifacts/magi-planning/claude-code/**), Edit(//**/artifacts/magi-planning/claude-code/**)"
---

# 3 モデル合議で実装計画を立案する（MAGI Planning）

3 社のモデル（`CASPER-3`・`BALTHASAR-2`・`MELCHIOR-1`）に同じ課題と根拠資料を渡し、依頼の前提と変更の必要性を検証して独立に実装計画を立案させ、必要最小限の設計に統合する。**プロファイルは既定で `standard`（Opus・Neon・Astra）、`--profile deep` 指定時は `deep`（Fable・Carbon・Astra）**を使う。**3 ユニットすべてが揃うことを必須（3/3 厳格）**とし、いずれかが未導入・未ログイン・取得失敗した場合は自動交代や縮退実行を行わず停止する。1 社を利用枠不足等で欠席させる場合のみ、残り 2 社の控えモデルからユーザーが選んだ 1 体を代理出席させ、欠席席の重点レンズを引き継いで 3 モデル・3 レンズ・3/3 完了を維持できる。

1. **調査と中立な課題整理**: 対象の既存コード・仕様・関連機能を調べ、特定の 1 案へ誘導しない中立な `problem.md`（既存の粗い候補群を参考材料として渡す場合のみ任意で `candidates.md`）を作成する。`problem.md` には依頼の原文を引用し、**目的**・**提案された手段**・**確定制約（承認済み事項・明示された必須指定・既存契約）**・**未確認事項**を分けて書く（固定と明言されていない手段は確定制約に入れず、不明な意図は推測で確定しない）。根拠となるファイルは `--reference` で共有範囲に含める。
2. **欠席・代理の選択（必要時のみ確認）**:
   - **通常時**: 質問せずに選択プロファイルの 3 社で進める。
   - **欠席社と代理モデルの両方が指定済み**: 質問せずに `--absent <社> --substitute <unit>` で進める。
   - **欠席社のみ指定（代理未指定）**: 既定の代理を自動で決めず、現在のプロファイルと欠席社で選べる残り 2 社の 2 候補（OpenAI 控え: `sol`、Google 控え: `neon` / `carbon`、Anthropic 控え: `opus` / `fable` のうち該当する 2 体。選んだ会社は 2 体分の利用枠を消費する旨を明記）を提示してユーザーに質問し、回答を待つ。
3. **事前確認と入力固定（3/3 必須）**: 実行準備で推論を行わずに参加ユニットの外部 CLI ログイン状態と `agy models` の対象モデル実在を確認し（Claude・Codex のモデル権限は実行時に検証）、1 体でも利用不可ならその場で停止して不足ユニットとログイン手順を案内する。通過時のみ `materials/` とユニット別の `prompt-*.md`（共通 `context_sha256`、欠席時は席順で欠席席の重点レンズを代理へ引き継ぎ）を固定する。
4. **3 ユニット並列実行と欠損時の再試行・欠席切替**: 選択構成の 3 ユニットを並列で起動する。事前確認失敗や実行中に 1 社が利用枠切れ等で失敗した場合は自動交代せず停止し、失敗理由を示したうえで次の選択肢をユーザーに確認する（別プロファイルへの自動切替は行わず、2 社以上が同時に使えない場合は非対応として停止し回復を案内する）。
   - **① 回復後に再試行**: 事前確認失敗時は元の `exec`（段階実行は同じフォルダへ `prepare`）を再実行し、実行中失敗時は同じフォルダで未完了ユニットのみ再試行（外部 CLI は `run`、ネイティブ担当はサブエージェント再実行＋`record`）する。
   - **② 失敗社を欠席にして新規実行（元の欠席社がない、または回復済みで 1 社欠席に収まる場合のみ）**: 代理 2 候補（選んだ会社は 2 体分の枠を消費）から 1 体を選び、元の入力（事前確認失敗時は元の課題・任意候補・`--reference`、固定後の失敗時は当該フォルダの `materials/problem.md`・存在すれば `materials/candidates.md`・`reference_paths` と同じプロファイル）を引き継いで 3 体を新規実行する。
5. **実コード照合と最小設計への統合（このターンで停止）**: 3 ユニットの回答を実際のコード・設定・契約と照合し、採否は一致数ではなく実コードと仕様の根拠で決める。
   - **最小構成の採用基準**: 「変更不要」「既存機能で対応」「より単純な別解」も正規の結論とする（未調査や該当コード未発見は変更不要の根拠にしない）。変更する場合は目的と確定制約を満たす最小案を土台に不足を補う要素だけを採用し、根拠のない機能追加・設定・抽象化・多段化・過剰防御は外す。既存の公開契約・互換性・権限/安全境界・データ保護・障害復旧は、実コードや契約で不要と示せる場合を除き維持する。
   - **判断の留保**: コードで確かめられない目的・事業判断・選好は確認事項としてユーザーに委ねる。推奨が依頼の手段と異なり、手段の必須性が未確認の場合は、依頼手段に沿った最小案も併記して選べるようにする。
   - **出力構成**: 冒頭に結論の要約（推奨方針と確認事項の有無。代理出席時は「2 社・3 モデル構成（欠席社と代理モデル）」も明記）を示し、比較には表、構成・フロー・分岐の整理には図（Mermaid やテキスト図など）を適宜用いて次の 4 項目を提示し**このターンで停止する（コード変更には進まない）**。確認できた事実と推測・未確認事項を区別し、末尾に実行フォルダのパスを添える。
     - **推奨する最小設計（または変更不要の根拠と利用手順）**: 構成・実装ステップ・検証計画（統合時に提案から外した主な過剰要素があればその理由も添える）
     - **合意事項と分岐点の比較**: 3 ユニットが一致した前提・方針と、意見が割れた設計判断の比較・推奨根拠
     - **マイノリティレポート（少数意見の採否と根拠）**: 1〜2 ユニットのみが挙げた指摘・リスク・別解の採否判断（安全・データ損失・復旧に関わる指摘は不採用でも残す）
     - **確認事項**: ユーザーが決める仕様判断・経路未確認の安全懸念（両立せず後戻りしにくい対立分岐が実コード照合後も残る場合は `magi-vote --from-run <実行フォルダ>` を提案する）

## Claude Code での実行

プロファイル既定は `standard`（`opus`=`opus-reviewer`［`claude-opus-5-6`］、`astra`=Codex CLI、`neon`=`agy` CLI）、`--profile deep` 指定時は `deep`（`fable`=`fable-planner`［`claude-fable-5-2`］、`astra`=Codex CLI、`carbon`=`agy` CLI）を使う。1 社欠席時は `--absent <欠席社> --substitute <代理ユニット>`（代理候補に `claude` が選ばれれば `opus`=`opus-reviewer`［`claude-opus-5-6`］／`fable`=`fable-planner`［`claude-fable-5-2`］がネイティブ追加される）を指定する。事前確認（3/3 必須）で 1 体でも未ログイン・不在ならエラー停止するため、指示に従ってログイン後に再実行するか、欠席・代理の切り替えをユーザーに確認する。

対象 checkout 外の一時ファイル（`/tmp/<slug>-problem.md` 等）で `--problem-file <課題ファイル>`（任意で `--candidates-file <候補ファイル>`、標準入力 `-` は片方のみ可）を渡し、`exec --prepare-only` で作成・事前確認・入力固定を 1 コマンドで行える（実行フォルダのファイルを直接編集する場合は下の段階実行を使う）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" exec --product claude-code planning <slug> [--profile <プロファイル>] [--absent <欠席社>] [--substitute <代理ユニット>] --problem-file <課題ファイル> [--candidates-file <候補ファイル>] [--cd <dir>] [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}" --prepare-only
```

段階実行では `new-run` が出力した実行フォルダの `problem.md`（必要に応じて `candidates.md`）を編集してから `prepare` を実行する。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" new-run --product claude-code planning <slug> [--profile <プロファイル>] [--absent <欠席社>] [--substitute <代理ユニット>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" prepare <実行フォルダ> [--cd <dir>] [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}"
```

`prepare` の出力でプロファイル・各ユニットの `provider`・`effective_effort`・プロンプトパスを確認し、同じターンでネイティブ担当（`provider=agent` の全ユニット: 通常 1 体、自社欠席時 0 体、自社代理追加時 2 体並列）と外部 CLI 担当（1〜3 体）を並列起動する。
- ネイティブ担当（`opus`→`opus-reviewer`、`fable`→`fable-planner`）: 該当する各ユニットについて Agent ツールの `subagent_type` に対応するサブエージェントを指定し、`model` 引数は省略し、`effort` には `prepare` が出力した該当ユニットの `effective_effort` を渡して `<実行フォルダ>/prompt-<unit>.md` の絶対パスを渡す。完了後に各ユニットを `record` で記録する（`record` の `--effort` には Root の `${CLAUDE_EFFORT}` を渡す）。
- 外部 CLI 担当（通常 2 体、自社欠席時 3 体、自社代理追加時 1 体）: 下の `run` を実行する（一部失敗時は `--only <ユニット>` またはそのまま `run` で未完了のみ再試行）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" run <実行フォルダ> [--only <ユニット>] --effort "${CLAUDE_EFFORT}" [--timeout <秒>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" record <実行フォルダ> <ネイティブ担当> --answer-file - --effort "${CLAUDE_EFFORT}"
```

失敗を記録する場合は `record <実行フォルダ> <ネイティブ担当> --failed --reason "<理由>" --effort "${CLAUDE_EFFORT}"` を使う。`status.json` で選択構成の 3/3 すべてが `completed` になったら外部 CLI 担当の `<unit>/answer.md` を Read し、ネイティブ担当の返答・実コードと照合して統合結果を返してこのターンで停止する。
