## OpenCode での実行

OpenCode では隔離 Git worktree を使わず、単発・非並行の直接編集のみ `delegate-implementer` サブエージェントへ委任する（小さく簡単に確認できる修正は共通方針どおり Root が直接行う）。中断後の復旧や差し戻し修正は [recovery.md](references/recovery.md) の worktree 手順・直接編集の再委任手順を使わず、残った差分を確認したうえで Root が直接引き取る。次のいずれかに当たる場合は委任せず Root が直接実装する。

- 複数の編集を並行に進める必要がある場合
- 現在のワークスペース自体が対象 Git リポジトリのトップレベルでない場合（非 Git ディレクトリ、入れ子リポジトリ、ワークスペース外の `--cd <dir>` 等）
- 担当パス自体に未コミット変更または未追跡ファイルがある場合
- テスト等で書き換えられうる既存の未追跡ファイルがあり、委任先の変更と安全に区別できない場合
- 専用定義 `delegate-implementer` を利用できない場合（利用できなかった理由を報告する）

1. 委任前に親リポジトリで `git --no-optional-locks status --short --untracked-files=all`、`git --no-optional-locks diff`、`git --no-optional-locks diff --cached` を確認し、担当外の既存変更がある場合は結果を控えておく。
2. OpenCode の `subagent` ツールで `agent: "delegate-implementer"`（親モデル継承）を起動し、要件・完了条件・担当ファイル（リポジトリルート相対パス）・参考箇所・確認方法を渡す（`model` 引数は渡さない）。
3. 完了後、同じ 3 コマンド（`git --no-optional-locks status --short --untracked-files=all`、`git --no-optional-locks diff`、`git --no-optional-locks diff --cached`）を委任前の控えと照合し、委任先の変更が担当パスのみにとどまることと意図しない未追跡ファイルが増えていないことを確かめる。委任前から変更があったファイルに担当外編集が混ざった場合は `git restore` 等で上書き復元せず、停止して確認する。
