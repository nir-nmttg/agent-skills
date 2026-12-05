#!/usr/bin/env bash
# ほかの実行フォルダのテストが終わるのを待ってから、コマンドを実行する（並行する Haiku どうしが DB を取り合わないように）。
#
# 使い方: locked.sh <コマンド> [引数...]
#   シェルの機能（パイプ、&& など）を使うときは locked.sh bash -c '...' のように渡す
set -euo pipefail

(($#)) || { sed -n '4,5p' "$0" | sed 's/^# \{0,1\}//' >&2; exit 1; }
script_dir=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
source "$script_dir/repo-root.sh"

root="$repo_root/artifacts/delegate-implementation/claude-code"
mkdir -p "$root"
wait=${HAIKU_IMPLEMENTATION_LOCK_WAIT:-300}
[[ $wait =~ ^[0-9]+$ ]] || { echo "エラー: HAIKU_IMPLEMENTATION_LOCK_WAIT は秒数で指定してください" >&2; exit 1; }

exec perl -MFcntl=:flock -e '
  my ($lock, $wait) = (shift, shift);
  $^F = 255;
  open(my $fh, ">>", $lock) or die "ロックを開けません: $!\n";
  my $waited = 0;
  until (flock($fh, LOCK_EX | LOCK_NB)) {
    print STDERR "テストの順番待ち: ほかの実行フォルダのテストが終わるのを待っています（最大 ${wait} 秒）\n" if $waited == 0;
    if ($waited >= $wait) {
      print STDERR "ほかの実行フォルダのテストが ${wait} 秒たっても終わらないため、待つのをやめました。しばらくしてから再実行してください\n";
      exit 75;
    }
    sleep 1;
    $waited++;
  }
  exec @ARGV or die "実行できません: $!\n";
' "$root/.test-lock" "$wait" "$@"
