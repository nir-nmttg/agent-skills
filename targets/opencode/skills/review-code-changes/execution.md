## OpenCode での実行

未設定・外部 CLI 未ログイン時の既定担当は `root`（親モデル継承・読み取り専用の `followup-reviewer` 1 体）。導入時の自動検出または `/configure-reviews` でログイン済みの外部 CLI 担当（Astra・Opus・Neon）が設定されていれば外部 CLI 担当のみに任せる（単発変更は `--team` を渡す）。外部 CLI の推論ティアは **`T3` 固定**（全員 `high`・既定タイムアウト 15 分）のため `--effort` は省略できる（記録用に `--root-model <Rootのモデル名>` は任意指定可）。

共有範囲を事前に確定できる通常レビューは `exec` を使う（外部 CLI 担当なら作成・固定・並列実行まで 1 コマンドで進み、単体既定 `root` のときは入力固定後に停止するため `followup-reviewer` を 1 体起動して `record` で記録する。範囲省略時や事前確認時は `--prepare-only` か下の段階実行を使う）。要件は対象 checkout 外の一時ファイル（`/tmp/<slug>-requirements.md` 等）に用意して `--requirements-file <要件ファイル>` で渡す。

```bash
agent-skills review --product opencode exec changes <slug> --requirements-file <要件ファイル> [--team <担当>] [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>] [--root-model <Rootのモデル名>] [--timeout <秒>] [--prepare-only]
```

段階実行（`new-run` 後に `requirements.md` を記入して `prepare`）・外部 CLI 担当の再試行（一部失敗時は同じ `<実行フォルダ>` に `run`）・`root` の記録（単体既定レビューおよび `--followup` 再レビューで `followup-reviewer` 実行後に `record`）は次を使う。

```bash
agent-skills review --product opencode new-run changes <slug> [--team <担当>]
agent-skills review --product opencode prepare <実行フォルダ> [--cd <dir>] [--base <ref> | --commit <sha> | --uncommitted] [--path <相対パス>] [--exclude-path <除外パターン>] [--include-generated] [--reference <参照ファイル>]
agent-skills review --product opencode run <実行フォルダ> [--only <担当>] [--root-model <Rootのモデル名>] [--timeout <秒>]
agent-skills review --product opencode exec changes <slug> --followup <前回の実行フォルダ> --fixes-file <修正内容ファイル> [--cd <dir>] [--prepare-only]
agent-skills review --product opencode record <実行フォルダ> root [--answer-file <回答ファイル>] [--model <Rootのモデル名>]
```

- 外部 CLI 担当を使う場合、対象コード・差分は設定した外部プロバイダ（OpenAI / Anthropic / Google）へ送信される。秘密情報を含めないこと。
- 単体既定レビュー・修正箇所の再レビュー（`root`）は `followup-reviewer` を **1 体だけ**起動し、完了通知 `<background-result kind="subagent">` を受け取るまで別のサブエージェントを起動しない。
- `shell` ツールの実行が時間超過でバックグラウンドへ自動移行した場合は、完了通知を待ち、同じコマンドを再実行しない。

共有範囲はコマンド出力または `run.json` で確認する。起動・記録の詳細は [起動・記録と再レビュー](references/review-workflow.md)、担当とタイムアウトは [担当と経路](references/reviewers.md) を参照する。
