## OpenCode での実行

OpenCode の Root はオーケストレーターに専念する。小さく簡単に確認できる修正のみ共通方針どおり Root が直接行い、まとまった実装は `agent-skills delegate` 経由で隔離 worktree 上の Codex CLI（Luna・`workspace-write`）へ委任する。

1. 要件・完了条件・担当ファイル・確認方法（秘密情報除外）を対象 checkout 外の一時ファイル（`/tmp/<slug>-implement.md` 等）に書き、次を実行する。

   ```bash
   agent-skills delegate implement [--cd <dir>] --request-file <依頼ファイル> [--worktree-run <実行フォルダ>] [--no-link-deps] [--timeout <秒>]
   ```

2. 完了後に差分を確認し、要件・担当範囲に合うことを確認してから反映する（破棄時は `--discard` で片づける）。中断・競合時は [委任が止まったとき・差分を反映できないとき](references/recovery.md) の `worktree` コマンドを `delegate` に読み替えて対応する。

   ```bash
   agent-skills delegate diff <実行フォルダ> [--stat]
   agent-skills delegate apply <実行フォルダ> [--keep]
   agent-skills delegate cleanup <実行フォルダ> --discard
   ```

- 対象コードと依頼内容は外部プロバイダ（OpenAI）へ送信される。秘密情報を含めないこと。
- 外部 CLI が未ログイン等で委任できない場合は、オーケストレーター専念を守るため Root が大規模実装を肩代わりせず、停止してログイン方法（`codex login`）を案内する。
- `shell` ツールの実行が時間超過でバックグラウンドへ自動移行した場合は、完了通知を待ち、同じコマンドを再実行しない。
