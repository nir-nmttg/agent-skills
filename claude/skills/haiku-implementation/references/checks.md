# worktree で DB・Docker の確認を行う

- 対象 worktree のコードが動くコマンドを指示書に書き、`prompt.md` にある `locked.sh` 経由で実行させる。元の checkout をマウントしたコンテナでの `docker compose exec` では worktree の変更を確かめられない。
- Compose では、worktree をプロジェクトディレクトリにした使い捨てコンテナを使える。共有のテスト用 DB を使う場合は、対象の Compose プロジェクトと接続先を確認し、DB は起動済みのものを使う。

  ```bash
  docker compose -f <元のリポジトリ>/compose.yaml --project-directory <worktree> -p <プロジェクト名> run --rm --no-deps <サービス> <テストのコマンド>
  ```

- ロックは委任先どうしを直列化する。Claude やユーザーも同じ共有 DB を並行して使わない。条件を確認できないテストは統合後に扱う。本番や外部サービスへの書き込みは委任しない。
