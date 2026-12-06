#!/usr/bin/env bash
# Antigravity の global skill links と読み取り専用の CLI 状態を確認する。
set -uo pipefail
if (( $# )); then printf '使い方: bash %q\n' "${BASH_SOURCE[0]}" >&2; exit 2; fi
script_dir=$(cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)
source "$script_dir/repo-root.sh" || exit 1
source "$script_dir/dist-common.sh" || exit 1
dist_init_git "$repo_root"
python_bin=${AGENT_SKILLS_PYTHON:-python3}

printf '**Antigravity スキルの基本確認**\n\n'
if ! dist_find_target_id "$repo_root/dist/targets.tsv" antigravity; then
  echo 'Antigravity の登録情報がありません。'
  exit 0
fi
if ! entries=$(dist_package_ready "$repo_root" "$DIST_ID"); then
  echo '配布物が不足しています。上記の診断を確認してください。'
  exit 0
fi
skills_link=$(dist_destination "$DIST_SKILLS_ENV" "$DIST_SKILLS_DEFAULT" "$DIST_SKILLS_SUBDIR") || {
  echo 'Antigravity のスキル導入先を解決できません。' >&2; exit 1;
}
printf '対象: `dist/%s/skills` / global skills: `%s`\n\n' "$DIST_ID" "$skills_link"
git_path=$(command -v git || true)
if [[ -z $git_path ]]; then
  printf 'Git: ❌ 未導入（`brew install git` 等で導入してください）\n\n'
elif dist_is_apple_xcrun_git "$git_path"; then
  printf 'Git: ⚠️ `%s`（Apple xcrun シム。サンドボックス内で `xcrun_db` エラーが出やすいため、`brew install git` で Homebrew 版を導入し `PATH` で `/usr/bin` より前に配置することを推奨）\n\n' "$git_path"
else
  printf 'Git: ✅ `%s`\n\n' "$git_path"
fi

printf '| スキル | 既定位置のリンク |\n| --- | --- |\n'
while IFS=$'\t' read -r id kind name; do
  [[ $id == "$DIST_ID" && $kind == skills ]] || continue
  source="$repo_root/dist/$id/skills/$name"
  dest="$skills_link/$name"
  if [[ -L $dest && $dest -ef $source ]]; then link='✅ 配布先へリンク済み'
  elif [[ -L $dest || -e $dest ]]; then link='⚠️ 同名の項目を確認'
  else link='未リンク'; fi
  printf '| %s | %s |\n' "$name" "$link"
done <<< "$entries"

if [[ ${DIST_RULES_MODE:-} == link ]] && grep -q $'\trules\t' <<<"$entries"; then
  rules_link=$(dist_destination "$DIST_RULES_ENV" "$DIST_RULES_DEFAULT" "$DIST_RULES_SUBDIR") || {
    echo 'Antigravity のルール導入先を解決できません。' >&2; exit 1;
  }
  echo
  printf 'global rules: `%s`\n\n' "$rules_link"
  printf '| ルール | 既定位置のリンク |\n| --- | --- |\n'
  while IFS=$'\t' read -r id kind name; do
    [[ $id == "$DIST_ID" && $kind == rules ]] || continue
    source="$repo_root/dist/$id/rules/$name"
    dest="$rules_link/$name"
    if [[ -L $dest && $dest -ef $source ]]; then link='✅ 配布先へリンク済み'
    elif [[ -L $dest || -e $dest ]]; then link='⚠️ 同名の項目を確認'
    else link='未リンク'; fi
    printf '| %s | %s |\n' "$name" "$link"
  done <<< "$entries"
fi

agy=
if command -v agy >/dev/null 2>&1; then
  agy=$(command -v agy)
elif [[ -n ${HOME:-} && -x $HOME/.local/bin/agy ]] &&
  "$python_bin" -I -S -B -- "$script_dir/runtime-install.py" is-safe-exec-dir "$HOME/.local/bin" >/dev/null 2>&1; then
  agy="$HOME/.local/bin/agy"
fi
if [[ -z $agy ]]; then
  echo
  echo '`agy` CLI は PATH と `~/.local/bin/agy` に見つかりません。モデル一覧と Antigravity の採用状態は未確認です。'
else
  echo
  echo '### Antigravity CLI'
  echo
  echo "使用する CLI: \`$agy\`"
  if model_list=$("$agy" models 2>&1); then
    echo '`agy models` に表示されたモデル:'
    echo
    echo '```text'
    printf '%s\n' "$model_list"
    echo '```'
  else
    echo '`agy models` でモデル一覧を確認できませんでした。'
  fi
  echo
  echo '`agy -p /skills --output-format json` の採用元と呼び出し区分:'
  echo
  echo '| スキル | Antigravity の採用状態 |'
  echo '| --- | --- |'
  version_output=$("$agy" --version 2>/dev/null || true)
  agy_version=$(sed -En 's/[^0-9]*([0-9]+\.[0-9]+\.[0-9]+).*/\1/p' <<<"$version_output" | head -1)
  if [[ -z $agy_version ]] || ! "$python_bin" -I -S -B - "$agy_version" <<'PY'
import sys
parts = tuple(int(part) for part in sys.argv[1].split("."))
sys.exit(0 if parts >= (1, 5, 14) else 1)
PY
  then
    echo '`agy` 1.5.14 以降を確認できないため、Antigravity の採用元と呼び出し区分は未確認です。'
  else
    skills_json_file=$(mktemp "${TMPDIR:-/tmp}/agent-skills-antigravity-skills.XXXXXX") || {
      echo '`/skills` の一時出力先を用意できないため、採用元と呼び出し区分は未確認です。'
      skills_json_file=
    }
    if [[ -n $skills_json_file ]] && "$agy" -p /skills --output-format json --settings '{"disableSlashCommands":false}' >"$skills_json_file" 2>/dev/null; then
      if report=$("$python_bin" -I -S -B - "$skills_json_file" "$repo_root/dist/$DIST_ID/skills" "$entries" <<'PY'
import json
from pathlib import Path
import sys

json_path, root, listing = sys.argv[1:]
try:
    skills = json.loads(Path(json_path).read_text(encoding="utf-8"))["command"]["data"]["skills"]
except (TypeError, ValueError, KeyError):
    print("CLI の応答に command.data.skills がないため、採用元は未確認です。")
    raise SystemExit(0)

if not isinstance(skills, list):
    print("CLI の skills 一覧が不正なため、採用元は未確認です。")
    raise SystemExit(0)
expected_names = set()
for line in listing.splitlines():
    fields = line.split("\t")
    if len(fields) == 3 and fields[0] == "antigravity" and fields[1] == "skills":
        expected_names.add(fields[2])
if not expected_names:
    print("配布対象のスキル一覧を読み取れないため、採用元は未確認です。")
    raise SystemExit(0)

def real_skill_path(raw_path):
    path = Path(raw_path).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    if path.name == "SKILL.md":
        path = path.parent
    return path.resolve()

for name in sorted(expected_names):
    expected_path = (Path(root) / name).resolve()
    source = expected_path / "SKILL.md"
    frontmatter = source.read_text(encoding="utf-8").split("---", 2)[1]
    expected_invocable = "disable-model-invocation: true" not in frontmatter
    matches = [entry for entry in skills if isinstance(entry, dict) and entry.get("name") == name]
    if not matches:
        print(f"| {name} | 未検出 | Antigravity の一覧にありません |")
    elif len(matches) > 1:
        print(f"| {name} | ⚠️ 同名競合 | 一覧に {len(matches)} 件あります |")
    else:
        entry = matches[0]
        actual_path = real_skill_path(entry["path"]) if isinstance(entry.get("path"), str) else None
        invocable = entry.get("model_invocable")
        path_matches = actual_path == expected_path
        mode_matches = isinstance(invocable, bool) and invocable == expected_invocable
        if path_matches and mode_matches:
            status = "✅ 採用元・呼び出し区分が一致"
        else:
            problems = []
            if not path_matches:
                problems.append(f"採用元 `{actual_path or '未確認'}`")
            if not mode_matches:
                problems.append("呼び出し区分が配布定義と不一致または未確認")
            status = "⚠️ 同名競合 / " + "; ".join(problems)
        print(f"| {name} | {status} |")
PY
      ); then
        printf '%s\n' "$report"
      else
        echo 'JSON の採用状態を照合できませんでした。'
      fi
    else
      echo '`/skills` を読み取れなかったため、採用元と呼び出し区分は未確認です。'
    fi
    [[ -z $skills_json_file ]] || rm -f -- "$skills_json_file"
  fi
  echo
  echo 'モデルの実行権限・実行環境・本体 workflow の動作は未確認です。モデル実行やレビューは行っていません。'
fi

if "$python_bin" -I -S -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
  "$python_bin" -I -S -B -- "$script_dir/check-review.py" antigravity
  if runtime_root=$(dist_runtime_root 2>/dev/null) && bin_dir=$(dist_bin_dir 2>/dev/null); then
    "$python_bin" -I -S -B -- "$script_dir/runtime-install.py" diagnose \
      --product antigravity --checkout "$repo_root" --runtime-root "$runtime_root" --bin-dir "$bin_dir" --alias "$DIST_ALIAS"
  else
    echo
    echo '### 専用 CLI (`agent-skills`)'
    echo
    echo '- 状態: ⚠️ 要確認（HOME または XDG_DATA_HOME / AGENT_SKILLS_BIN_DIR が未設定のため診断できません）'
  fi
else
  echo 'レビュー担当および専用 CLI の確認には Python 3.9 以降が必要です。'
fi
