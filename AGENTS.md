# agent-skills

Claude Code・Codex・Antigravity・OpenCode 向けの汎用スキルを管理する。特定プロジェクトのコードに依存するスキルは置かない。セキュリティ監査のスキルは別のリポジトリ（nir-nmttg/security-audit-workflow）で管理し、ここには置かない。各エージェントの作成・変更ルールはこのファイルに集約する。

## 配置と呼び出し設定

| 内容 | 手で編集する場所 | 配布先 |
| --- | --- | --- |
| スキルの目的・判断・通常手順 | `skills/<名前>/definition.md` | 各製品の `SKILL.md` |
| 一つのスキルで使う資料・処理 | `skills/<名前>/{references,scripts,assets}/` | 当該スキルの同名ディレクトリ |
| 製品別の表示・ツール・実行章 | `targets/<製品>/skills/<名前>/{settings.toml,execution.md}` | 製品の本文・frontmatter・UI 設定 |
| サブエージェント | `targets/claude-code/agents/*.md`・`targets/codex/agents/*.toml`・`targets/antigravity/agents/*.md`・`targets/opencode/agents/*.md` | `dist/<製品>/agents/` |
| サブエージェントのモデル・推論レベル | `targets/agent-policies.toml` | `dist/<製品>/agents/`・`dist/<製品>/skills/*/SKILL.md` へ注入 |

- `definition.md` の先頭を `+++` で囲み、TOML で `name`、`description`、`invocation`（`auto` / `manual`）を書く。共通原稿にはそのスキルに共通の判断を一度だけ書く。製品別の実行章を使う場合だけ `{{execution}}` を末尾の独立した行に一つ置く。
- `targets/<製品>/skills/<名前>/execution.md` の先頭見出しは `targets/<製品>/target.toml` の `display_name` に合わせた `## <display_name> での実行` に統一する。Codex・Antigravity・OpenCode のホスト実行コマンドは専用 CLI `agent-skills <サブコマンド>` に統一し（`check-skills`・`update-skills` の `PATH` 未解決時フォールバックと非ホストの `scripts/rename-files.py` を除く）、複数環境同時導入時に製品依存となるサブコマンド（`review`・`configure-reviews`・`magi`・`check-skills`・`update-skills`）にはサブコマンド直後に `--product <製品>` を明示する。スキル相対スクリプト参照は `scripts/<ファイル名>` に統一して `<このスキル>`・`<review.py>`・`$SKILL_DIR`・`./scripts/` などの修飾付き表記を使わない。リファレンス参照は全環境で Markdown リンク `[ラベル](references/<ファイル名>.md)` に統一し、バッククォート参照を使わない。委任エージェントのモデル・推論レベル識別子は直書きせず、`{{agent_model:<agent>}}` / `{{agent_effort:<agent>}}` で参照する。
- ホスト（サンドボックス外）実行が必要なコマンドは `host_commands = ["scripts/..."]` で宣言する（共通は `definition.md`、製品固有のみ `settings.toml`、重複禁止）。`targets/<製品>/target.toml` に `host_execution_note`（`{commands}` を含む 1 行）が定義されている製品だけ、生成時に実行章の末尾へ自動追記する。`cli_host_commands = true` を設定した製品（Antigravity・Codex・OpenCode）では、`scripts/cli_manifest.py` の定義を通じて `agent-skills <サブコマンド>` 表記へ自動変換し、対象製品一覧を `dist/cli-targets.txt` へ生成する。
- 複数スキルで共有するルートの資料は `references = ["資料名.md"]`、同じ製品で必要な別スキルは `requires = ["スキル名"]` で宣言する。製品ごとの追加依存は `settings.toml` に書き（`definition.md` と重複させない）、必要なサブエージェントは `agents` に定義のファイル名を列挙する。共用スクリプトは `shared_scripts`（リポジトリ直下の `scripts/`）または `target_scripts`（製品の `scripts/`）にファイル名を列挙する（`cli_host_commands = true` の製品では `check-skills`・`update-skills` フォールバックと非ホストスクリプトを除き `dist/` へ重複複製せず checkout 正本を参照する）。製品内の複数スキルで使う資料は `targets/<製品>/references/` に置き、`target_references` に列挙する（レビュー手順は `review-workflow.md`・`reviewers.md`）。生成時に依存・規約を検査して必要な資材だけを同梱し、CI で配布物を再生成して照合する。導入時は選択した製品一式の展開を確認し、スキル間の依存は再解決しない。
- 登録済み製品は `targets/<製品>/target.toml` の配置・配布形式を使う。対象を絞る場合は `include_skills` にスキル名を列挙し、必須依存を含める。メイン checkout の `dist/<製品>/{skills,agents}/` をユーザーのディレクトリに配置する（原則シンボリックリンク、Codex の `agents/*.toml` のみ管理ヘッダー付き実ファイルコピー）。導入・更新・解除でグローバルやプロジェクトの指示ファイルを変更しない。
- Claude Code・Antigravity・OpenCode は `/スキル名`、Codex は `$スキル名` で呼ぶ。`manual` から Claude Code・Antigravity の `disable-model-invocation: true`、OpenCode の `disable-model-invocation: true` と `metadata.opencode/autoinvoke: false` の併記、Codex の `policy.allow_implicit_invocation: false` を生成する。
- 名前は kebab-case にし、フォルダ名と frontmatter の `name` を一致させる。
- 本文・description・ユーザーへの報告は日本語で簡潔にする。識別子・コマンドなどは原文を保つ。
- 既存の呼び出し方針を維持する。新規スキルは通常の自動選択を基本とし、ユーザーが指定した場合は明示指定専用にする。
- Codex の frontmatter は `name`・`description` を基本とし、UI 表示は `settings.toml` に書き、呼び出し区分と合わせて `agents/openai.yaml` に生成する。Claude 専用の設定・変数を持ち込まない。
- Codex の `agents/openai.yaml` には `interface.short_description`（何をするかの短い説明）と `interface.default_prompt`（`$skill-name` を含む依頼文の例）を必ず設定し、`interface.display_name` は設定しない。`short_description` は `$` の候補に表示されるので、引数を取るスキルは先頭に引数の形（例 `[--profile standard|deep]`）を書く。

## 別のモデルに任せるとき

- 原則として、自社モデルは各製品のネイティブのサブエージェントツールで呼び出し、他社モデルは CLI で呼び出す。Claude Code・Codex はこの方式に統一する。Antigravity でも探索・実装・確認の委任および修正箇所の確認（再レビュー 1 体）はカスタムサブエージェント（`targets/antigravity/agents/*.md`）と `invoke_subagent` に統一し、具体的なモデル名と推論レベルを厳密に固定する Neon レビューと `magi-planning` のモデル呼び出しのみ外部 CLI（`agy` 等）を使う。OpenCode でも探索・実装・確認の委任と単体／再レビュー（`followup-reviewer`）はネイティブのカスタムサブエージェント（`targets/opencode/agents/*.md`・親モデル継承）と `subagent` ツールに統一し（実装委任は隔離 worktree を使わず単発の直接編集のみ委任、並行・担当パス dirty 時は Root が直接実装）、既存の 3 社レビュー体制に 4 社目としては組み込まない（外部 CLI 利用時は `root` を含めない）。
- Claude スキルで別の Claude に作業を任せるときは、`targets/claude-code/agents/` に定義したサブエージェントを Agent ツールで呼ぶ。`claude -p` で別のセッションを起動しない。リポジトリのフォルダのセッションでしかできない作業（worktree への移動、PR の Auto-fix）を任せるときだけは、デスクトップアプリのツール（`mcp__ccd_session__start_session`）でそのフォルダのセッションを起動してよい。
- Codex CLI（`codex exec`）は、他社製品（Claude Code・Antigravity・OpenCode）から GPT モデルを呼ぶレビューおよび `magi-planning` に使う。`codex exec` を呼ぶ実行（`scripts/review_providers.py`）では `-c model_context_window=1000000 -c model_auto_compact_token_limit=900000` を付け、1M コンテキストで動かす。
- サブエージェントの定義は、ファイル名と定義の `name` を一致させ、利用するツールは役割に必要なものに絞り、description に呼び出し元のスキルを書く（Antigravity は `subagent: true`・`mainAgent: false`、OpenCode は `mode: subagent` と `permissions` を設定する）。モデルと推論レベルは `targets/<製品>/agents/*` に `model`・`effort`・`model_reasoning_effort` を手書きせず、`targets/agent-policies.toml` で次の 3 モードを一元定義して `scripts/build-skills.py` で自動注入する。
  - `fixed`: 探索・実装・確認の委任（Claude Code・Codex・Antigravity）および `magi-planning` 専用（`fable-planner`）の固定設定（Claude Code・Codex はフルのモデル ID 例 `claude-haiku-5-5`・`claude-fable-5-2`・`gpt-6-luna` と推論レベル、Antigravity はモデルティア `flash` / `pro`）を注入する。
  - `inherit`: 修正箇所確認・OpenCode の単体既定レビュー用の `followup-reviewer`、および OpenCode の探索・実装・確認委任（`delegate-explorer`・`delegate-implementer`・`delegate-checker`）向けに親モデル・推論レベル継承とする（Claude Code・Antigravity は `model: inherit` を注入し、Codex・OpenCode はモデル指定キーを注入せず親を継承する）。
  - `root_mapped`: ネイティブレビューおよび `magi-planning` 用の `opus-reviewer`・`astra-reviewer` 向けに、`scripts/review_providers.py` の `REVIEWER_EFFORT_TABLE` からモデルとフォールバック既定値を取得して注入する（`default_tier` は `review_providers.py` の `high` 既定ティアとの一致を検証し、対応表変更時の明示確認を兼ねる）。
- Claude Code のスキルから呼ぶときは `subagent_type` を必ず指定し、`model` 引数は渡さない（別名しか受け付けず、親と同じ系統なら親のモデルになって固定が外れる）。推論レベルを親または `exec --prepare-only` / `probe` が出力した `effective_effort` に合わせるときだけ `effort` 引数を渡す。
- Codex では探索・実装・確認を `luna-*`（`gpt-6-luna` / `max`）、実装レビューおよび `magi-planning` の Astra 担当を `astra-reviewer` のサブエージェントで呼ぶ。全製品の実装レビューでは、すべての担当に Root の現在の推論レベルを渡し、Root 系統に応じた内部ティア（`T1`〜`T6`：Codex・Claude・Carbon 以外の Gemini / 既定は `low`→`T1`・`medium`→`T2`・`high`→`T3`・`xhigh`→`T4`・`max`→`T5`・`ultra`→`T6`、Carbon は `low`→`T2`・`medium`→`T3`・`high`→`T5`、Gemini 4 に `max`/`ultra` は未提供、OpenCode はモデル・推論レベルに関わらず `T3` 固定で `--effort` 省略可）へ変換したうえで、内部対応表（`scripts/review_providers.py`）を通じて各担当のモデルと推論レベルを決める（担当 `root` は変換表を通さず親の推論レベルを維持）。出力は Neon（`agy`）が `T1`=`low`・`T2`=`medium`・`T3`=`high`・`T4`/`T5`/`T6`=`xhigh`（`agy models` の既知モデル順位に対して実在確認し、中間欠損時は品質優先で上位モデルへ丸め、上位もなければ次点へフォールバックする）、Opus（`claude`）が `T1`=`low`・`T2`=`medium`・`T3`=`high`・`T4`=`xhigh`・`T5`/`T6`=`max`、Astra（`codex`）が `T1`=`low`・`T2`=`medium`・`T3`=`high`・`T4`=`xhigh`・`T5`=`max`・`T6`=`ultra` とする。外部 CLI のタイムアウトは内部ティアに応じて全担当一律で決める（`T1` 5 分 / `T2` 10 分 / `T3` 15 分 / `T4` 20 分 / `T5`・`T6` 30 分。必要時は `--timeout <秒>` で上書き可）。他製品から使う Claude 系（Opus）は Claude Code CLI、GPT 系（Astra）は Codex CLI、Gemini 系（Neon）は `agy` CLI で起動する。
- Antigravity の Root はセッションで選択したモデルを使い、委任対象の探索・実装・確認はカスタムサブエージェント（`delegate-explorer` `flash`・`delegate-implementer` `pro`・`delegate-checker` `flash`）を `invoke_subagent` で `Model` 引数を省略して呼び出す（小さく簡単に確認できる編集や短い確認は Root が直接行う）。ティア変換と記録の正確さのためレビュー実行時に `--root-model <Rootのモデル名>` を渡す（未指定時は 4 段階の Gemini 既定扱い）。
- 各製品の実装レビューは設定ファイル未作成時は自製品だけで完結させる（Claude Code は Opus、Codex は Astra、Antigravity は Neon、OpenCode は `root`［`followup-reviewer` 1 体］。単発の上書きは `--team` を使う）。`scripts/link-skills.sh` の導入・更新時は設定ファイル未作成の製品のみログイン済み外部 CLI を自動検出して `${XDG_CONFIG_HOME:-~/.config}/agent-skills/reviews/<製品>.json` を初期作成し、既存設定は維持する（OpenCode ではログイン済み他社 CLI が 1 件以上あれば `root` を外して外部担当のみを保存し、0 件なら単体既定の `root` を使う。`root` と外部担当の混在・4 社目化は禁止）。担当の保存は `changes` のみとし、旧設定の `plan` は読み飛ばす（手動での再検出・上書きは `configure-reviews` の `auto` を実行する）。全製品で共通の `scripts/review.py` を使い、固定した `prompt.md` に対し自社サブエージェント（`record` で記録）と外部 CLI 担当（`run` で並列実行）を並列起動して `status.json` に要求値・Root 系統（`root_family`）・内部ティア（`effort_tier`）・適用値（`effective_effort`）を集約する。保存した担当は実装レビューと一括整備で同じ選択を使う。予定した担当全員の完了を確認し、委任実装を含む変更や一括整備の工程では未完了のまま完了・コミットしない。
- `magi-planning`（`scripts/magi.py`）は明示指定で独立立案（`planning`）から評決（`vote`）まで進め、比較対象が複数指定された場合や立案結果の引き継ぎ時は評決のみ行う。各工程で 3/3 完了を必須とする。保存先と内部の `kind` には `magi-planning`・`magi-vote` を維持し、CLI `exec` の工程指定は `planning`・`vote` とする。既定は `standard`（Astra `gpt-6.3-astra`［Codex は `astra-reviewer`］・Opus `claude-opus-5-6`［Claude Code は `opus-reviewer`］・Neon `gemini-4-neon`［`agy` CLI のみ］）、`--profile deep` は `deep`（Astra・Fable `claude-fable-5-2`［Claude Code は `fable-planner`］・Carbon `gemini-4-carbon`［`agy` CLI のみ］）を使う（`--from-run` は評決工程に渡し、立案時の構成と固定資料をそのまま継承する。`--profile`・`--candidates-file` は併用できない）。出力ティアは `standard` が実装レビューと同一、`deep` の Carbon が `T1`/`T2`=`low`・`T3`/`T4`=`medium`・`T5`/`T6`=`high`（Fable は Opus 相当、Astra は Astra 相当。OpenCode からの実行は `T3` 固定で `standard` は全員 `high`、`deep` は Astra・Fable が `high`・Carbon が `medium`）とする。選択構成の 3 ユニットのうち 1 体でも認証・モデル確認や実行に失敗した場合は停止し、3/3 完了時のみ統合する。
- レビュー・テストなど品質のゲートを自分の判断で使う条件は、「そのゲートが見つける欠陥が起きうる」と「そのゲートでその欠陥を見つけられる」の両方を満たす状況で決め、当たるか迷ったら使う。使わない条件は、どちらかを満たさない場合（意味や構造を変えない修正、そのゲートでは確かめられない変更）と、ユーザーが不要と言ったときにする。使うかどうかは変更の内容で決め、ファイル数・行数などの規模は、レビューを手厚くする目安にする。同じ依頼を別のモデルに渡すゲートは見落としを補い合い、ほかのゲートは見つける欠陥が違うので、条件に当たるものはすべて使う。再レビューの要否・範囲・上限は [共通基準](references/review-followup.md) に従う。修正箇所の確認は Root と同じモデルの読み取り専用サブエージェント 1 体（担当 `root`・`followup-reviewer`）で行い、作り方や要件の解釈が変わって全体を見直す場合は、現行の担当構成で新規レビューとして行う。
- 安全のための仕組みは、メインの権限モード（auto モードの分類器）では判断できない、スキル固有のこと（作業場所の境界など）と、正しさに要ることに絞る。
- サブエージェントの frontmatter の hook からスキルのスクリプトを呼ぶときは `${CLAUDE_CONFIG_DIR:-$HOME/.claude}/skills/<skill-name>/scripts/...` で参照し、スクリプトがなければ終了コード 2 で止まる形にする（2 以外の終了コードでは hook が素通りになる）。

## description と本文

- 自動選択の条件と目的は共通の `definition.md` の `description` に 200 文字以内で書き、製品別に上書きしない。モデル名・実行方法は実行章や担当設定に置く。想定フレーズは 2 つまでにする。発動漏れを許容し、常駐ルールやほかのスキルからの誘導で補わない。選択後の完了条件に必要な依存関係は維持する。
- `suggest-magi-planning` はユーザーに明示指定の方法を案内する提案専用スキルとする。`requires` は案内先の配布を保証するために使い、提案側から合議を起動しない。
- 明示指定専用のスキルは 120 文字以内で機能を説明する。自動選択用の想定フレーズや発動条件、設定と重複する「明示指定したときだけ使う」は書かない。
- サブエージェントは 120 文字以内で、呼び出し元のスキルと、何をするかを書く（Agent ツールの一覧として毎回読み込まれる）。
- 手順・選択肢・オプション・細かい発動条件は本文へ置く。確認してから使うスキルは、その条件と確認方法も本文に書く。
- SKILL.md には、目的（何を見つける・何を守るか）、使う・使わない条件、通常の流れを置く。まれにしか通らない分岐（失敗したときの代わり、再レビュー、細かな安全条件）は `references/` に置き、本文から Markdown リンク `[ラベル](references/...)` で読ませる。`${CLAUDE_SKILL_DIR}` を含むコマンドと、毎回の判断に使う規則は本文に残す。
- 複数スキルの判断基準はリポジトリ直下の `references/` に置き、生成されたスキルでは自身の `references/` を参照する。起動手順と権限の扱いは各エージェント側に置き、他製品のスキル・サブエージェントの定義を参照しない。
- 安全の条件を references に置くときは、本文に安全側の既定（読まなかったとき・満たさないときにどちらへ倒すか）を書く。
- 実行の記録は、あとで効果を確かめるのに要る最小限（判断の表と実行状態）にし、モデルに全文を書き写させない。

## スクリプトと実行結果

- 繰り返し使う定型処理は各スキルの `scripts/` にまとめる。短い指示だけで完結するスキルに不要なスクリプトや補助ファイルを増やさない。
- 複数製品で使う同じスキルの処理は `skills/<名前>/scripts/` に、複数スキルで使う処理はルートの `scripts/` に置く。
- Claude 用のスクリプトは `${CLAUDE_SKILL_DIR}/scripts/...` で参照し、実行に必要なコマンドだけを `allowed-tools` に指定する。Codex・Antigravity・OpenCode 用のホスト実行コマンドは専用 CLI `agent-skills <サブコマンド>` を使い、非ホストスクリプトのみスキルからの相対パスで参照する。ホストスクリプトを新設・改名する場合は、`scripts/cli_manifest.py` の `COMMANDS` を更新する（`build-skills.py` と `agent-skills-dispatch.py` はここから参照し、生成時に配布物との整合を検査する）。
- レポートなどの実行結果を保存する場合は、このリポジトリの `artifacts/<skill-name>/<product>/`（gitignore 済み。製品に依らないスキルは `artifacts/<skill-name>/`）へ置く。対象プロジェクトを編集するスキルは依頼された対象へ変更する。
- 保存先を求めるスクリプトは自身の物理パスを基準に `.agent-skills-root` を 1 パスで探し、ユーザー用ディレクトリのシンボリックリンク経由でも同じ場所を使う。

## 変更時の確認

- README.md は、最新版を使う人が知っておくべきことに絞る。導入・更新、スキルの選び方、コードの外部共有など利用前に判断が必要なことは本文に残す。
- 初めて読む人にも仕組みのメリットが直感的に伝わるよう、冒頭では身近な依頼例を使って、どの作業を任せられるかを示す。MAGI など名前だけでは用途が伝わりにくい機能は、一覧表の外で依頼例と回答例を対にして示す。
- 配置先・環境変数・トラブル対応・復旧手順は [設定とトラブルシューティング](docs/setup.md) にまとめ、変更時は該当箇所を更新する。過去の変更経緯や開発者向けの内部仕様・作成手順は README.md に重ねて書かず、必要に応じて参照先へリンクする。
- 追加・改名・機能や呼び出し方の変更時は README.md の該当する一覧を更新する。
  - 自動選択されるスキルは「パッシブスキル」配下の「開発系」の表にまとめ、作業の流れ（探索 → 設計 → 実装 → 確認 → レビュー）の順に並べる。
  - 明示指定専用のスキルは「アクティブスキル」の下にまとめる。
    - 振る舞いを変えずにコード・テスト・文書を整えるスキルは明示指定専用にし、「リファクタリング系」の表に入れる。
    - 合議を実行する `magi-planning` は「MAGI 系」の表に入れる。
    - スキル集の導入確認・更新に使うスキルは「導入系」の表に入れる。`check-skills` は「導入と更新」の導入手順にも書く。
    - スキルの動作や担当の設定に使うスキルは「設定系」の表に入れる。
    - ほかの明示指定専用スキル（作業管理など）は「補助系」の表に入れる。
    - 開発以外の作業に使うスキル（ファイルの整理など）は「雑務系」の表に入れる。
  - 各表は各製品で共通とし、同名のスキルを 1 行にまとめ、エージェントの列から対応する SKILL.md にリンクする。
  - 表には、できること（1 文）と、パッシブスキルだけ短い使う場面を書く。スキルは名前だけを書き（`/` や `$` を付けるとパスや変数に見えるため、呼び出し方は表の前の文で示す）、使い方の例は載せず、細かい条件・オプションは SKILL.md に任せる。新しい前提は「導入と更新」の「使う機能ごとの前提を確認する」にある 2 つの表（「自動のレビュー・委任で使う前提」と「スキル固有の前提」）のどちらかに足す。
- README.md を簡潔にするときも、開発フロー図は本文に折りたたまずに残す。依頼・調査から通常設計と MAGI の分岐、並列の立案・評決、実装・検証、並列レビュー、方針の見直し・結果報告までを一枚で追えることを重視する。仕様が変わったら、既存の図をベースにモデル別の色分けを保って更新する。
- README.md の表の外の文章は「。」ごとに改行し、表示でも改行されるよう、段落の途中の行末に `\` を付ける（リストの続きの行は字下げを揃える）。
- 全体を展開した checkout で Python 3.11 以降の `python3 scripts/build-skills.py --write` を実行し、生成物も含めて `--check --strict`、`scripts/check-descriptions.sh --strict`、`python3 -B scripts/run-tests.py`（`python3 -B -m unittest discover -s scripts/tests -v` 互換）、`git diff --check` を実行する。スクリプトを変えた場合は構文と変更した動作も確認する。
- 追加・改名・削除後のリンク更新は `scripts/link-skills.sh --claude`・`--codex`・`--antigravity`・`--opencode`（複数並記可）・`--all`・`--installed` で対象製品のリンクを加算更新する（他製品のリンクは維持し、個別解除は `--unlink --<製品>` または `--unlink --all` を使う）。サブエージェントの定義も対象製品のディレクトリ（`~/.claude/agents/`・`~/.codex/agents/`・`~/.gemini/config/agents/`・`~/.config/opencode/agents/`）に配置する（`CLAUDE_CONFIG_DIR` / `CODEX_HOME` / `XDG_CONFIG_HOME` があればその配下。Codex の `agents/*.toml` は `codex-cli 0.179.0` で確認されたシンボリックリンク拒否回避のため自己記述ヘッダー付きの実ファイルコピーで配置するため、`build-skills.py --write` 後の反映にも `link-skills.sh --codex` が必要）。Codex のスキル配置先は `${CODEX_HOME:-~/.codex}/skills/`、OpenCode のスキル配置先は `${XDG_CONFIG_HOME:-~/.config}/opencode/skills/` とする。Antigravity・Codex・OpenCode の導入では実リンク走査に基づき `${XDG_CONFIG_HOME:-~/.config}/agent-skills/cli.json`（`schema_version: 2`, `installed_products` 配列、CLI 製品 1 件時のみ `installed_product` を記録し 2 件以上は `null`）を更新し、`${AGENT_SKILLS_BIN_DIR:-~/.local/bin}/agent-skills` から checkout の `scripts/agent-skills` へ直接リンクする（CLI 対象製品が 0 件になった場合のみ自管理 CLI と `cli.json` を解除する。スクリプト修正は再リンク不要で即反映される）。
- リンクコマンドは、別の場所の同名ファイル・管理外リンクを無言上書きしない動作を維持する（退避して置換したい場合は `--backup-replace` を指定する）。非既定ブランチ・dirty 状態・worktree・別 checkout からの実行は警告付きで続行する。
