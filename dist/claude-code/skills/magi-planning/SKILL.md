---
name: magi-planning
description: "3モデルが独立に調査・立案し、実装計画を必要最小限の設計にまとめる。"
disable-model-invocation: true
argument-hint: "[--profile standard|deep] [--absent codex|claude|agy] [--substitute <unit>] [--cd <dir>] [--scope <dir> ...] [--reference <path> ...] [計画対象の説明]"
allowed-tools: "Bash(python3 -I -S -B *magi-planning/scripts/magi.py *), Read, Grep, Glob, Write(//**/artifacts/magi-planning/claude-code/**), Edit(//**/artifacts/magi-planning/claude-code/**)"
---

# 3 モデル合議で実装計画を立案する（MAGI Planning）

3 つの視点（`MELCHIOR-1`・`BALTHASAR-2`・`CASPER-3`）を担う 3 モデルに同じ課題と根拠資料を渡し、依頼の前提と変更の必要性を検証して独立に実装計画を立案させ、必要最小限の設計に統合する。

既定の `standard` は Astra・Neon・Opus、`--profile deep` は Astra・Carbon・Fable を使う。1 社を利用枠不足等で欠席（`--absent`）させる場合は、残り 2 社の控えモデル（OpenAI: `sol`、Google: `neon` / `carbon`、Anthropic: `opus` / `fable` のうち該当する 2 候補）からユーザーが選んだ 1 体を代理出席（`--substitute`）させ、欠席席の重点レンズを引き継いで 3 モデル・3 視点を維持する。

1. **課題整理**　Root は依頼と既存の仕様を確認し、特定の案に誘導しない中立な `problem.md` を作る。依頼原文を引用し、目的・提案された手段・確定制約・未確認事項を分けて書く。確定制約は承認済み事項、必須と明示された指定、既存契約に限り、意図が不明な点は未確認事項に残す。既存の候補案は任意の `candidates.md` にまとめる。
2. **共有範囲の決定**　コード案件では各モデルが調査経路を選べるよう、次の範囲を共通の入力とする。
   - 共有可能な Git リポジトリでは実行例の `--scope .` が標準。`--cd` がサブディレクトリでもリポジトリ全体を指す。ディレクトリ指定がある場合や上限を超えた場合は、`.` をルート相対のディレクトリに置き換える。複数なら `--scope` を繰り返す。
   - 対象は追跡済みの UTF-8 通常ファイルの作業ツリー版（未コミット変更を含む）。機密名・リンク・バイナリ・単体 5 MB 超などは除外し、合計 5,000 件・50 MB のいずれかを超えると準備が止まる。必要な未追跡ファイルは `--reference` で追加する。
   - Git 管理外のコードは `--scope .` と `--reference` を併用して明示資料だけを渡す。範囲を絞った場合も、適用される規約や仕様書は共有可能な範囲で `--reference` に含める。
   - Git 管理下で共有を個別ファイルに限る場合、またはコードを扱わない依頼では、`--scope` を省き、必要な資料を `--reference` で指定する。ファイル限定時は `--prepare-only` で自動同梱される指示書も含めて共有範囲内に収まることを確かめてから起動する。
3. **準備と並列実行**　代理が未確定なら有効な 2 候補を示し、選んだ会社の利用枠を 2 体分消費することを伝えてユーザーに選んでもらう。3 者の認証とモデルの事前確認後、共通資料と各担当のプロンプトを固定し、3 者を並列起動する。
   - ファイル名での除外だけでは内容の機密性は判断できない。共有可否が不明な場合は `exec --prepare-only` で準備し、`materials/codebase-index.txt`（範囲指定時）と追加資料を確認して、担当の起動前にユーザーに確認する。
   - 失敗時は理由を伝えて停止する。回復後に同じ資料で未完了分だけを再試行するか、1 社欠席なら代理を選んで同じ課題・範囲・プロファイルで新規実行するかをユーザーに確認する。2 社以上が使えない場合は回復を待つ。開始後に資料を変える場合は新規実行する。
4. **結果の扱い**　`status.json` で 3 者全員の `completed` を確認する。
   - **`magi-vote` の候補作成**　実行フォルダをそのまま `--from-run` で評決に引き継ぐ。
   - **単独実行**　Root が各 `<unit>/answer.md`（受領済みの返答は再利用可）の根拠を固定資料・実コード・仕様と照合し、以下の基準で統合する。調査範囲の不足や固定後の変更が判断に影響する場合は明記する。
   - **最小構成の採用基準**　目的と確定制約を満たす最も簡潔な案を選び、必要な要素だけを補う。既存機能で足りる場合は根拠と利用手順を示し、資料不足で判断できない場合は未確認とする。既存の公開契約・互換性・権限/安全境界・データ保護・障害復旧は、実コードや契約で不要と示せる場合を除き維持する。
   - **判断の留保**　コードで確かめられない目的・事業判断・選好は確認事項としてユーザーに委ねる。推奨が依頼の手段と異なり、手段の必須性が未確認の場合は、依頼手段に沿った最小案も併記して選べるようにする。
   - **単独実行の出力**　冒頭に結論の要約（推奨方針と確認事項の有無。代理出席時は「2 社・3 モデル構成（欠席社と代理モデル）」も明記）を示し、比較には表、構成・フロー・分岐の整理には図（Mermaid やテキスト図など）を適宜用いて次の 4 項目を提示し**このターンで停止する（コード変更には進まない）**。確認できた事実と推測・未確認事項を区別し、末尾に実行フォルダのパスを添える。
     - **推奨する最小設計（または変更不要の根拠と利用手順）**: 構成・実装ステップ・検証計画（統合時に提案から外した主な過剰要素があればその理由も添える）
     - **合意事項と分岐点の比較**: 3 ユニットが一致した前提・方針と、意見が割れた設計判断の比較・推奨根拠
     - **マイノリティレポート（少数意見の採否と根拠）**: 1〜2 ユニットのみが挙げた指摘・リスク・別解の採否判断（安全・データ損失・復旧に関わる指摘は不採用でも残す）
     - **確認事項**: ユーザーが決める仕様判断・経路未確認の安全懸念（両立せず後戻りしにくい対立分岐が実コード照合後も残る場合は `magi-vote --from-run <実行フォルダ>` を提案する）

## Claude Code での実行

Anthropic 系ユニット（`opus`=`opus-reviewer`［`claude-opus-5-6`］、`fable`=`fable-planner`［`claude-fable-5-2`］）はサブエージェント、他社ユニット（`astra`・`sol`=Codex CLI、`neon`・`carbon`=`agy` CLI）は外部 CLI で実行する。1 社欠席時は `--absent <欠席社> --substitute <代理ユニット>` を指定する。

対象 checkout 外の一時ファイル（`/tmp/<slug>-problem.md` 等）で `--problem-file <課題ファイル>`（任意で `--candidates-file <候補ファイル>`、標準入力 `-` は片方のみ可）を渡し、`exec --prepare-only` で作成・事前確認・入力固定を 1 コマンドで行える（実行フォルダのファイルを直接編集する場合は下の段階実行を使う）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" exec --product claude-code planning <slug> [--profile <プロファイル>] [--absent <欠席社>] [--substitute <代理ユニット>] --problem-file <課題ファイル> [--candidates-file <候補ファイル>] [--cd <dir>] --scope . [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}" --prepare-only
```

段階実行では `new-run` が出力した実行フォルダの `problem.md`（必要に応じて `candidates.md`）を編集してから `prepare` を実行する。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" new-run --product claude-code planning <slug> [--profile <プロファイル>] [--absent <欠席社>] [--substitute <代理ユニット>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" prepare <実行フォルダ> [--cd <dir>] --scope . [--reference <参照ファイル>] --effort "${CLAUDE_EFFORT}"
```

`prepare` の出力で各ユニットの `provider`・`effective_effort`・プロンプトパスを確認し、同じターンでネイティブ担当（`provider=agent` の全ユニット、0〜2 体）と外部 CLI 担当（1〜3 体）を並列起動する。
- ネイティブ担当（`opus`→`opus-reviewer`、`fable`→`fable-planner`）: 該当する各ユニットについて Agent ツールの `subagent_type` に対応するサブエージェントを指定し、`model` 引数は省略し、`effort` には `prepare` が出力した該当ユニットの `effective_effort` を渡して `<実行フォルダ>/prompt-<unit>.md` の絶対パスを渡す。完了後に各ユニットを `record` で記録する（`record` の `--effort` には Root の `${CLAUDE_EFFORT}` を渡す）。
- 外部 CLI 担当: 下の `run` を実行する（一部失敗時は `--only <ユニット>` またはそのまま `run` で未完了のみ再試行）。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" run <実行フォルダ> [--only <ユニット>] --effort "${CLAUDE_EFFORT}" [--timeout <秒>]
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/magi.py" record <実行フォルダ> <ネイティブ担当> --answer-file - --effort "${CLAUDE_EFFORT}"
```

失敗を記録する場合は `record <実行フォルダ> <ネイティブ担当> --failed --reason "<理由>" --effort "${CLAUDE_EFFORT}"` を使う。
