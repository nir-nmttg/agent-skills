## OpenCode での実行

OpenCode の `subagent` ツールで `agent: "delegate-checker"`（親モデル継承）を指定し、作業場所・コマンド・条件・ログ保存先を渡す（`model` 引数は渡さない）。対象（`--cd <dir>` 等）がワークスペース外の場合や専用定義が使えない場合は Root が直接確認する。

ログ保存先は `/tmp` 配下に実行ごとに用意する。CI ログは Root がホスト側で `gh` を使って取得し、`/tmp` 配下に保存したファイルを渡す。Git 管理下で検査コマンドを実行する場合は、開始時の clean / dirty や成否・中断を問わず、実行前後の `git --no-optional-locks status --short --untracked-files=all` と `git --no-optional-locks diff HEAD` を照合して意図しない変更がないか確認する（未コミット変更がある作業ツリーでファイルを書き換えうる検査を行う場合は、読み取り専用の確認を優先するか Root が内容を確認して実行する）。
