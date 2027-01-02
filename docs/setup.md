# 設定とトラブルシューティング

[導入と更新](../README.md#導入と更新) に戻る。

## 困ったとき

| 状況 | 対処 |
| --- | --- |
| スキルが表示されない | 新しいチャットを開くか、アプリを再起動する。Antigravity CLI では `/skills reload` も使える。 |
| `agent-skills` が見つからない | 導入時の警告にあるディレクトリを `PATH` に追加する。既定の配置で zsh を使う場合は `~/.zshenv` に `export PATH="$HOME/.local/bin:$PATH"` を追加する。 |
| Antigravity・OpenCode が別のスキルを読む | `~/.agents/skills/` や `~/.claude/skills/` に同名のスキルがないか確認する。 |
| チャットから更新できない | メインの checkout を既定ブランチに切り替え、`bash scripts/update-skills.sh --installed` で導入済み全製品を更新する。 |
| リンクだけを張り直したい | リポジトリのルートで `scripts/link-skills.sh --installed` を実行する。 |

## 配置先と環境変数

導入・更新・解除では、グローバルやプロジェクトの指示ファイルを変更しない。スキルとサブエージェントはシンボリックリンクで配置し、Codex のサブエージェントだけは管理ヘッダー付きのファイルをコピーする。

| 製品 | スキル | サブエージェント |
| --- | --- | --- |
| Claude Code | `~/.claude/skills/` | `~/.claude/agents/` |
| Codex | `~/.codex/skills/` | `~/.codex/agents/` |
| Antigravity | `~/.gemini/config/skills/` | `~/.gemini/config/agents/` |
| OpenCode | `~/.config/opencode/skills/` | `~/.config/opencode/agents/` |

- 別の製品を追加しても、導入済み製品のリンクは維持される。
- 既存の同名ファイル、手動編集した管理コピー、管理外のリンクは保持する。退避して置き換える場合だけ、導入コマンドに `--backup-replace` を付ける。
- Codex・Antigravity・OpenCode は `~/.local/bin/agent-skills` を checkout 内の `scripts/agent-skills` にリンクする。この 3 製品をすべて解除すると、自動配置した CLI のリンクと `cli.json` も削除する。

配置先や動作を変更できる環境変数は次のとおり。

| 環境変数 | 変更する場所・対象 |
| --- | --- |
| `CLAUDE_CONFIG_DIR` | Claude Code のスキル・サブエージェント |
| `CODEX_HOME` | Codex のスキル・サブエージェント |
| `AGENT_SKILLS_BIN_DIR` | 専用 CLI の入口 |
| `XDG_CONFIG_HOME` | OpenCode のスキル・サブエージェント、専用 CLI とレビューの設定 |
| `XDG_CACHE_HOME` | `agy` のモデル一覧キャッシュ |
| `XDG_STATE_HOME` | `--backup-replace` の退避先 |
| `AGENT_SKILLS_PYTHON` | 導入・更新・導入確認で探索する Python 候補。必要なバージョンを満たす範囲で優先され、専用 CLI は `cli.json` の `python_bin` を使う |
| `DELEGATE_IMPL_LINK_DIRS` | 実装委任の worktree 作成時にリンクする依存ディレクトリ名。`:` 区切りで既定一覧を置き換える |

## sparse checkout

sparse checkout では、導入前に `scripts` と使う製品すべての配布物（`dist/claude-code`・`dist/codex`・`dist/antigravity`・`dist/opencode`）を展開する。以下は Codex の例。ほかの製品では、パス中の `codex` を使う製品のディレクトリ名に置き換える。

```bash
# cone
git sparse-checkout add scripts dist/codex

# non-cone
git sparse-checkout add '/.agent-skills-root' '/.gitignore' '/scripts/' '/dist/targets.tsv' '/dist/cli-targets.txt' '/dist/codex/'
```

## 専用 CLI の実行許可

実行許可はサブコマンドごとに設定でき、更新後も維持される。OpenCode では個別承認を推奨する。

| サブコマンド | 主な処理 |
| --- | --- |
| `review`・`magi` | 資料と回答の保存、外部 CLI の起動。`magi` は準備段階でも認証とモデル一覧を照会する |
| `configure-reviews`・`check-skills` | ログイン状態やモデルの確認。`configure-reviews` は設定変更や実際の応答確認も行う |
| `worktree`（Codex） | 実装委任用の隔離 worktree の準備・差分確認・反映・片づけ |
| `list-github-todos`・`git-pr-state` | GitHub や Git の情報の読み取り |
| `rename-run` | `artifacts/rename-files/` に実行フォルダを作成 |
| `update-skills` | Git で最新版を取り込み、リンクを再同期 |

`update-skills` は毎回承認し、`magi`・`rename-run` も個別承認を推奨する。

| 製品 | 許可するコマンドの指定方法 |
| --- | --- |
| Codex | `prefix_rule(pattern=["agent-skills", "<サブコマンド>"], decision="allow")` |
| Antigravity | `command(agent-skills <サブコマンド>)` |

## OpenCode の補足

OpenCode でローカルモデルを使う場合、サブエージェントの並列数は実行環境の資源に合わせる。

旧 `agent-skills delegate` で作成した未反映の worktree（`artifacts/delegate-implementation/opencode/` 配下）が残っている場合は、`python3 scripts/worktree.py diff <実行フォルダ>` で確認する。採用時は `apply`（反映後に自動片づけ）、破棄する場合だけ `cleanup --discard` を使う。

## バージョンを戻す

1. 現在の版で `scripts/link-skills.sh --unlink --all` を実行し、OpenCode を含む全製品の管理リンクを解除する。
2. checkout を目的の版に戻す。専用 CLI の入口が残っている場合は `readlink "${AGENT_SKILLS_BIN_DIR:-$HOME/.local/bin}/agent-skills"` でリンク先を確認する。別の checkout や管理外のファイルの場合は変更せず、ここで止める。
3. 対象 checkout の `scripts/agent-skills` へのリンクが残っていれば、そのリンクを外す。入口を外した場合だけ `~/.config/agent-skills/cli.json`（`XDG_CONFIG_HOME` が絶対パスなら、その配下の `agent-skills/cli.json`）を削除する。
4. 戻した版の手順で導入し、`check-skills` で確認する。専用 CLI を使う場合は `agent-skills version` も確認する。必要に応じて退避先 `${XDG_STATE_HOME:-$HOME/.local/state}/agent-skills/backup/` からファイルを復元し、`configure-reviews` でレビュー担当を再設定する。

[導入と更新](../README.md#導入と更新) に戻る。
