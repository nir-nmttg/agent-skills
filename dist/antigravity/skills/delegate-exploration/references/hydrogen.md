# Antigravity で Hydrogen に委任する条件

1. **Root のモデルと推論レベルの確認**
   - CLI では現在の会話で `/model` と `/effort` を確認し、選択中の Root モデルと推論レベルを確かめる。画面の `Extra` は CLI の `xhigh` として指定する。
   - Root のモデルや推論レベルが空、`auto`、取得不能、または Hydrogen が提供しない値の場合は推測せず、委任を開始しない。
2. **標準 Orchestrator の handoff 判定**
   - 現在の会話が標準 Orchestrator で、Planner が選択中の Root、Executor が Hydrogen、両者の推論レベルが一致し、作業場所も正しいと確認できる場合は、標準 handoff に委任し `agent-skills hydrogen` や別の `agy` を二重起動しない。
   - CLI v1.5.14 以降は `/model` の Orchestrator 行から Tab で Executor と effort を確認できる。アプリでは Model selector と Settings > Models > Orchestrator Settings を確認する。
3. **`agent-skills hydrogen` による分離起動と役割別の権限境界**
   - 標準 Orchestrator を使わない Root では、`agent-skills hydrogen <explore|verify|implement>` に必須引数 `--effort <Rootのeffort>` を付けて実行する。runner は PATH 上または安全な `~/.local/bin/agy` の `agy` を探し、事前の `agy models` 呼び出しを省いて直接 `--model gemini-4-hydrogen-<effort>`・`--sandbox --disable-slash-commands --output-format stream-json` と `GIT_OPTIONAL_LOCKS=0` で起動する（`--dangerously-skip-permissions` は使わない）。起動失敗時（有効な `init` 未取得・モデル不一致・権限拒否以外の非 0 終了）のみ診断用に `agy models` を実行して原因を stderr に添える（起動前の引数・前提エラーは終了コード 2、起動後の失敗は非 0 終了コード）。
   - 役割別の権限設定は `toolPermission: "proceed-in-sandbox"` を基本とし、全役割で外部通信・MCP（`mcp(*)`・`read_url(*)`・`execute_url(*)`・`download_url(*)`）を拒否する。加えて `explore` は `write_file(*)` と `command(*)` を拒否し、`verify` は `write_file(*)` を拒否する。
   - runner は元の `prompt.md` を書き換えずにメモリ上でのみ固定標識（`[AGENT_SKILLS_WORKER_MODE]`）付きのワーカー契約ヘッダを先頭へ結合し、スキル参照・再委任・`.git` の直接読取・Git 書き込み操作を抑止する。worktree や `refactor-codebase` でのファイル移動・削除は `git mv`/`git rm` ではなく通常操作（`mv`/`rm` 等）で行い、`git add`/`git commit`/`git stash` 等は行わない。
4. **成否判定と失敗時の扱い**
   - `init.model` が `gemini-4-hydrogen-<Rootのeffort>` と一致し、`result.denied_actions`・権限拒否エラー（`permissions.deny` ヒットや `stderr` の拒否文脈を含む）がなく、`result.status` が `SUCCESS` で応答が空でない場合だけ成功として扱う。
   - モデル・effort・ログイン状態を確認できない場合や、`denied_actions`・権限拒否・空応答・タイムアウト等で失敗した場合は Hydrogen 委任の未完了として記録する（失敗時は `--cd` 外またはメイン checkout の `.agent-skills-root` を持つリポジトリの `artifacts/` 配下の実行フォルダへ、`0700` ディレクトリ・`0600` ファイルで試行別の生ログを保存する。長い実装・検証で延長が必要な場合は `--timeout <秒>` または `--timeout 0` を指定できる）。Root が代わりに作業を続ける場合も Hydrogen 完了とは扱わず、Root による代行と明記する。
