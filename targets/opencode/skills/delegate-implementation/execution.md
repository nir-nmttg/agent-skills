## OpenCode での実行

OpenCode の Root はオーケストレーターに専念する。小さく簡単に確認できる修正のみ共通方針どおり Root が直接行い、まとまった実装は単発・非並行でも常に隔離 worktree を使って `agent-skills delegate` 経由で Codex CLI（Luna・`workspace-write`）へ委任する。

1. 要件・完了条件・担当ファイル・確認方法（秘密情報除外）を対象 checkout 外の一時ファイル（`/tmp/<slug>-implement.md` 等）に書き、次を実行する（同じ隔離 worktree での差し戻し・継続修正は `--worktree-run <実行フォルダ>` を付ける）。

   ```bash
   agent-skills delegate implement [--cd <dir>] --request-file <依頼ファイル> [--worktree-run <実行フォルダ>] [--no-link-deps] [--timeout <秒>]
   ```

2. 完了後に `diff` で差分を確認し、要件・担当範囲に合うことを確認してから `apply` で反映する（`apply` は反映成功後に worktree を自動で片づけるため通常完了後の `cleanup` は不要。残す場合のみ `--keep`、不採用の差分を破棄する場合は `cleanup --discard` を使う）。中断・競合・片づけ失敗時は [委任が止まったとき・差分を反映できないとき](references/recovery.md) の `<worktree コマンド>` を `agent-skills delegate` に読み替えて対応する。

   ```bash
   agent-skills delegate diff <実行フォルダ> [--stat]
   agent-skills delegate apply <実行フォルダ> [--keep]
   agent-skills delegate cleanup <実行フォルダ> --discard
   ```

- 対象コードと依頼内容は外部プロバイダ（OpenAI）へ送信される。秘密情報を含めないこと。
- 外部 CLI の未導入・未ログイン等で委任できない場合は、共通手順および [recovery.md](references/recovery.md) の「起動できない場合は Root が実装」は適用せず停止し、原因と対処（未導入なら Codex CLI の導入、未ログインなら `codex login`）を案内する。
- `shell` ツールの実行が時間超過でバックグラウンドへ自動移行した場合は、完了通知を待ち、同じコマンドを再実行しない。
