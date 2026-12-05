#!/usr/bin/env bash
# haiku-implementer の PreToolUse hook。Haiku が worktree の外を変えてしまう事故を止める。
# 悪意のある回避（sh -c で包むなど）は想定しない。監視はメインのセッションの権限（auto モードの分類器など）に任せる。
#
# 標準入力に hook の JSON を受け取り、許可なら終了コード 0、止めるなら理由を標準エラーに出して終了コード 2 で終わる。
# 作業場所として認めるのは、artifacts/delegate-implementation/claude-code 配下で worktree.py prepare により準備済みの実行フォルダだけ。
set -uo pipefail

deny() { printf '%s\n' "$*" >&2; exit 2; }

script_dir=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
source "$script_dir/repo-root.sh" || deny "delegate-implementation の guard.sh: repo-root.sh を読み込めないため止めました"

if [[ ${1:-} == --self-check ]]; then
  config_dir="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
  expected_guard="$script_dir/guard.sh"
  linked_guard="$config_dir/skills/delegate-implementation/scripts/guard.sh"
  expected_agent="$repo_root/dist/claude-code/agents/haiku-implementer.md"
  linked_agent="$config_dir/agents/haiku-implementer.md"
  [[ -f $linked_guard && $linked_guard -ef $expected_guard ]] ||
    deny "guard.sh のリンク先が現在の配布物と一致しません（${linked_guard}）。scripts/link-skills.sh --claude を実行してください"
  [[ -f $linked_agent && $linked_agent -ef $expected_agent ]] ||
    deny "haiku-implementer.md のリンク先が現在の配布物と一致しません（${linked_agent}）。scripts/link-skills.sh --claude を実行してください"
  command -v jq >/dev/null || deny "jq が見つかりません（brew install jq）"
  command -v perl >/dev/null || deny "perl が見つかりません"
  echo "OK: guard.sh と haiku-implementer.md のリンクを確認しました"
  exit 0
fi

command -v jq >/dev/null || deny "delegate-implementation の guard.sh: jq がないため止めました（brew install jq）"
command -v perl >/dev/null || deny "delegate-implementation の guard.sh: perl がないため止めました"

real_path() {
  perl -MCwd=abs_path -MFile::Basename=dirname,basename -e '
    my $p = shift;
    my @rest;
    while (!-e $p && !-l $p) {
      my $parent = dirname($p);
      exit 1 if $parent eq $p;
      unshift @rest, basename($p);
      $p = $parent;
    }
    my $r = abs_path($p);
    exit 1 unless defined $r;
    print join("/", $r, @rest), "\n";
  ' "$1"
}

input=$(cat)
field() { jq -r "$1 // \"\"" <<<"$input" 2>/dev/null || deny "delegate-implementation の guard.sh: hook の入力を読めないため止めました"; }
tool=$(field .tool_name) || exit 2
cwd=$(field .cwd) || exit 2

root="$repo_root/artifacts/delegate-implementation/claude-code"
root_real=$(cd -P "$root" 2>/dev/null && pwd) ||
  deny "実行フォルダの置き場所 $root がありません。worktree.py prepare で準備した worktree で作業してください"

real() { [[ $1 == /* ]] && real_path "$1" || (cd "${cwd:-$PWD}" 2>/dev/null && real_path "$1"); }

run_of() {
  local p=$1 run
  [[ $p == "$root_real"/* ]] || return 1
  run=${p#"$root_real"/}
  run=${run%%/*}
  [[ -n $run && -f $root_real/$run/worktree.json && -d $root_real/$run/worktree ]] || return 1
  printf '%s\n' "$root_real/$run"
}

workplace_hint="作業場所は prompt.md の「作業場所（worktree）」です"

case $tool in
  Edit | Write)
    path=$(field .tool_input.file_path) || exit 2
    [[ -n $path ]] || deny "file_path がありません"
    p=$(real "$path") || deny "パスを解決できないため止めました: $path"
    run=$(run_of "$p") || deny "worktree の外のファイルは編集できません: ${path}。${workplace_hint}"
    wt=$run/worktree
    [[ $p == "$wt"/* ]] || deny "worktree の外のファイルは編集できません: ${path}。${workplace_hint}"
    rel=${p#"$wt"/}
    [[ $rel != .git && $rel != .git/* ]] || deny "worktree の .git は編集できません: $path"
    ;;
  Grep | Glob)
    path=$(field .tool_input.path) || exit 2
    [[ -n $path ]] || deny "path を指定してください（省略するとメインの作業フォルダが対象になります）。${workplace_hint}"
    abs=$path
    [[ $abs == /* ]] || abs=${cwd:-$PWD}/$abs
    abs=$(sed -E -e 's#/+#/#g' -e ':a' -e 's#/\./#/#' -e 'ta' -e 's#/\.$##' <<<"$abs")
    lexical_ok=""
    if [[ /$abs/ != */../* ]]; then
      for base in "$root_real" "$root"; do
        [[ $abs == "$base"/* ]] || continue
        if run_of "$root_real/${abs#"$base"/}" >/dev/null; then
          lexical_ok=1
          break
        fi
      done
    fi
    if [[ -z $lexical_ok ]]; then
      p=$(real "$path") || deny "パスを解決できないため止めました: $path"
      run_of "$p" >/dev/null || deny "実行フォルダの外は検索できません: ${path}。${workplace_hint}"
    fi
    ;;
  Bash)
    cmd=$(field .tool_input.command) || exit 2
    cmd=${cmd//$'\\\n'/}
    cd_re='^[[:space:]]*cd[[:space:]]+("[^"]+"|'"'"'[^'"'"']+'"'"'|[^[:space:];&|]+)[[:space:]]*&&'
    [[ $cmd =~ $cd_re ]] ||
      deny "Bash は毎回メインの作業フォルダで始まります（cd は引き継がれません）。先頭に「cd <作業場所> &&」を付けてください。${workplace_hint}"
    dir=${BASH_REMATCH[1]}
    dir=${dir#[\"\']}
    dir=${dir%[\"\']}
    p=$(real "$dir") || deny "cd 先を解決できないため止めました: $dir"
    run_of "$p" >/dev/null || deny "cd 先が実行フォルダの外です: ${dir}。${workplace_hint}"
    sep='(^|[;&|(`[:space:]/])'
    git_cmd=$(perl -0777 -pe 's{(^|[;&|(\n])[ \t]*git(?:[ \t]+-C[ \t]+(?:"[^"\n`\$]*"|\x27[^\x27\n]*\x27|[^ \t;&|()`\$\n"\x27]+))?[ \t]+branch(?:[ \t]+(?:--show-current|-a|--all|-r|--remotes|-l|--list|-v|-vv|--verbose))*[ \t]*(?=$|[;&|)\n])}{$1}g' <<<"$cmd") ||
      deny "delegate-implementation の guard.sh: コマンドを判定できないため止めました"
    git_re="${sep}git([[:space:]][^;&|]*)?[[:space:]](commit|push|pull|fetch|remote|submodule|notes|am|stash|checkout|switch|reset|rebase|merge|cherry-pick|revert|tag|worktree|clean|branch|update-ref|config|gc|prune)([[:space:]]|$)"
    grep -Eq "$git_re" <<<"$git_cmd" &&
      deny "リポジトリの状態を変える git コマンドは使えません（worktree は .git をもとのリポジトリと共有しています）。必要なら報告に書いてください"
    opts='([[:space:]]+-[^[:space:]]+)*'
    pkg_re="${sep}((npm|pnpm)${opts}[[:space:]]+(install|i|ci|add|update|up|upgrade|uninstall|remove|rm|un)|yarn${opts}[[:space:]]+(add|install|remove|upgrade|up)|bundle${opts}[[:space:]]+(install|update|add)|gem${opts}[[:space:]]+install|pip3?${opts}[[:space:]]+(install|uninstall)|python3?${opts}[[:space:]]+-m[[:space:]]+pip${opts}[[:space:]]+(install|uninstall)|uv${opts}[[:space:]]+(add|remove|sync|lock|pip[[:space:]]+(install|uninstall|sync))|poetry${opts}[[:space:]]+(add|remove|install|update|lock|sync)|composer${opts}[[:space:]]+(install|require|update|remove)|cargo${opts}[[:space:]]+(add|install|update|remove)|go${opts}[[:space:]]+get|brew${opts}[[:space:]]+(install|upgrade))([[:space:]]|$)"
    grep -Eq "$pkg_re" <<<"$cmd" &&
      deny "依存パッケージのインストール・更新はできません（依存フォルダはもとのリポジトリへのリンクです）。必要なら報告に書いてください"
    if grep -Eq "${sep}uv${opts}[[:space:]]+run([[:space:]]|$)" <<<"$cmd" && ! grep -Eq -- '--no-sync([[:space:]]|$)' <<<"$cmd"; then
      deny "uv run は依存環境を同期してリンク先の .venv を書き換えるので、--no-sync を付けてください（例: uv run --no-sync pytest）"
    fi
    ;;
esac
exit 0
