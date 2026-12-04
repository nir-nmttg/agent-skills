# delegate-implementation のスクリプトで共有する関数。source して使う。

# snapshot <dir> [<除外するパスの一覧ファイル>]
# 作業ツリーの状態（未コミット・未追跡を含む、.gitignore 対象は除く）を、本物のインデックスに触れずに
# ツリーとして記録し、そのツリー ID を出力する。前後のツリーを比べれば、その間の変更だけを取り出せる。
snapshot() {
  local dir=$1 excl=${2:-} idx real p
  idx=$(mktemp "${TMPDIR:-/tmp}/delegate-implementation-index.XXXXXX")
  real=$(git -C "$dir" rev-parse --path-format=absolute --git-path index)
  if [[ -f $real ]]; then cp "$real" "$idx"; else rm -f "$idx"; fi
  GIT_INDEX_FILE=$idx git -C "$dir" add -A -- .
  # 除くパスは追加したあとでインデックスから外す（.gitignore 対象のパスを除外指定すると git add が失敗するため）
  if [[ -n $excl && -s $excl ]]; then
    while IFS= read -r p; do
      GIT_INDEX_FILE=$idx git -C "$dir" rm -r -q --cached --ignore-unmatch -- ":(top,literal)$p" >/dev/null
    done <"$excl"
  fi
  GIT_INDEX_FILE=$idx git -C "$dir" write-tree
  rm -f "$idx"
}

# runs_root  実行フォルダの親を出力する。
# ~/.claude/skills のシンボリックリンク経由で呼ばれても、リンク先のリポジトリを指す
runs_root() {
  local repo_root
  source "$(dirname "${BASH_SOURCE[0]}")/repo-root.sh" || return 1
  echo "$repo_root/artifacts/delegate-implementation/claude"
}

# run_path <path>  現行の実行ルート配下にあるフォルダの物理パスを出力する。
run_path() {
  local run_dir root root_real
  run_dir=$(cd -P -- "$1" && pwd) || return 1
  root=$(runs_root) || return 1
  if ! root_real=$(cd -P "$root" 2>/dev/null && pwd) || [[ $run_dir != "$root_real"/* ]]; then
    echo "エラー: 実行フォルダが $root の下にありません。new-run.sh で作ってください" >&2
    return 1
  fi
  printf '%s\n' "$run_dir"
}

# real_path <path>  実体のパスを出力する（存在しない末尾はそのままつなぐ）。相対パスは今のフォルダから
real_path() {
  local p=$1 rest="" r
  [[ $p == /* ]] || p=$PWD/$p
  while [[ ! -e $p && ! -L $p ]]; do
    rest=/${p##*/}$rest
    p=${p%/*}
    [[ -n $p ]] || p=/
  done
  r=$(perl -MCwd=realpath -e 'my $r = realpath($ARGV[0]); defined $r or exit 1; print $r' "$p") || return 1
  [[ $r == / ]] && r=""
  printf '%s%s\n' "$r" "$rest"
}
