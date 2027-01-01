#!/usr/bin/env bash
# スキルとサブエージェントの description の文字数を数え、上限を超えたものがないかを確かめる。
# Claude Code / Codex / Antigravity / OpenCode 別に、自動選択される description の文字数も出す。
#
# 使い方: scripts/check-descriptions.sh [--strict]
#   - 1 行に「種類（auto / manual / agent） 文字数/上限 名前」を出力する
#   - 上限: 自動で使う・確認されるスキルは 200 文字、明示的に呼び出すスキルとサブエージェント（Claude・Codex・Antigravity・OpenCode）は 120 文字
#   - サブエージェント（dist/claude-code/agents/*.md・dist/codex/agents/*.toml・dist/antigravity/agents/*.md・dist/opencode/agents/*.md）は、name とファイル名の一致と、model（Claude・Codex はフルのモデル ID、Antigravity はモデルティア、いずれも再レビュー専用の followup-reviewer のみ親継承を許可。OpenCode は許可済み 4 体のみで mode: subagent と model 未設定）も確かめる
#   - Codex の agents/openai.yaml に short_description・default_prompt がないか、display_name があれば指摘する
#   - 構造エラー（name・model 不正、openai.yaml 必須欠落等）があれば終了コード 1。文字数超過は既定で警告表示（--strict 指定時のみ終了コード 1）
set -euo pipefail

strict=0
if (( $# == 1 )) && [[ $1 == --strict ]]; then
  strict=1
elif (( $# > 0 )); then
  echo "使い方: scripts/check-descriptions.sh [--strict]" >&2
  exit 2
fi

repo_root=$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
source "$repo_root/scripts/dist-common.sh"
if ! py311=$(dist_find_python "(3, 11)"); then
  echo "エラー: scripts/check-descriptions.sh の実行には Python 3.11 以降が必要です。" >&2
  exit 1
fi

PYTHONSAFEPATH=1 exec "$py311" -I -B - "$repo_root" "$strict" <<'PY'
import json
from pathlib import Path
import re
import sys
import tomllib

repo_root = Path(sys.argv[1])
strict = sys.argv[2] == "1"

AUTO_LIMIT = 200
MANUAL_LIMIT = 120
CLAUDE_MODEL_RE = re.compile(r"\Aclaude-[a-z0-9-]+\Z")
CODEX_MODEL_RE = re.compile(r"\Agpt-[a-z0-9.-]+\Z")
ANTIGRAVITY_MODEL_RE = re.compile(r"\A(flash_lite|flash|pro)\Z")
ALLOW_IMPLICIT_FALSE_RE = re.compile(r"^[ \t]*allow_implicit_invocation:[ \t]*false([ \t]*(#.*)?)?$")
DISABLE_INVOCATION_RE = re.compile(r"^disable-model-invocation:[ \t]*true")
DISPLAY_NAME_RE = re.compile(r"^[ \t]+display_name:")
OPENCODE_AUTOINVOKE_FALSE_RE = re.compile(
    r'^[ \t]+(?:"opencode/autoinvoke"|\'opencode/autoinvoke\'|opencode/autoinvoke):[ \t]*false([ \t]*(#.*)?)?$'
)
OPENCODE_AUTOINVOKE_FALSE_ANY_RE = re.compile(
    r'^[ \t]*(?:"opencode/autoinvoke"|\'opencode/autoinvoke\'|opencode/autoinvoke):[ \t]*false([ \t]*(#.*)?)?$'
)


def has_opencode_autoinvoke_false(lines: list[str]) -> bool:
    in_metadata = False
    for line in lines:
        if not line.strip() or line.lstrip(" \t").startswith("#"):
            continue
        if not line.startswith((" ", "\t")):
            in_metadata = re.match(r"^metadata:[ \t]*(#.*)?$", line) is not None
            continue
        if in_metadata and OPENCODE_AUTOINVOKE_FALSE_RE.match(line):
            return True
    return False


def read_lf_lines(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    if text.endswith("\n"):
        text = text[:-1]
    return [line[:-1] if line.endswith("\r") else line for line in text.split("\n")] if text else []


def extract_frontmatter(path: Path) -> list[str]:
    lines: list[str] = []
    markers = 0
    for line in read_lf_lines(path):
        if line == "---":
            markers += 1
            continue
        if markers == 1:
            lines.append(line)
    return lines


def fm_value(lines: list[str], key: str) -> str:
    prefix = f"{key}:"
    found = [line[len(prefix):].lstrip(" \t") for line in lines if line.startswith(prefix)]
    return "\n".join(found)


over = 0
warn = 0
claude_context = 0
codex_context = 0
antigravity_context = 0
opencode_context = 0

skill_globs = (
    ("claude-code", "claude"),
    ("codex", "codex"),
    ("antigravity", "antigravity"),
    ("opencode", "opencode"),
)
for target_dir, target_label in skill_globs:
    skills_dir = repo_root / "dist" / target_dir / "skills"
    if not skills_dir.is_dir():
        continue
    for path in sorted(skills_dir.glob("*/SKILL.md"), key=lambda p: str(p)):
        if not path.is_file():
            continue
        skill_name = path.parent.name
        name = f"{target_label}/{skill_name}"
        fm = extract_frontmatter(path)
        desc = fm_value(fm, "description")
        if desc.startswith('"'):
            desc = json.loads(desc)
        ui_config = path.parent / "agents" / "openai.yaml"
        ui_lines = read_lf_lines(ui_config) if ui_config.is_file() else None
        is_manual = any(DISABLE_INVOCATION_RE.search(line) for line in fm) or (
            target_label == "codex"
            and ui_lines is not None
            and any(ALLOW_IMPLICIT_FALSE_RE.match(line) for line in ui_lines)
        )
        if is_manual:
            kind, limit = "manual", MANUAL_LIMIT
        else:
            kind, limit = "auto", AUTO_LIMIT
            if target_label == "codex":
                codex_context += len(desc)
            elif target_label == "antigravity":
                antigravity_context += len(desc)
            elif target_label == "opencode":
                opencode_context += len(desc)
            else:
                claude_context += len(desc)
        mark = ""
        if len(desc) > limit:
            mark += "  ← 上限超え（警告）"
            warn = 1
        if target_label == "codex":
            for key in ("short_description", "default_prompt"):
                key_re = re.compile(rf"^[ \t]+{key}:[ \t]*[^ \t]")
                if ui_lines is None or not any(key_re.match(line) for line in ui_lines):
                    mark += f"  ← openai.yaml に {key} がない"
                    over = 1
            if ui_lines is not None and any(DISPLAY_NAME_RE.match(line) for line in ui_lines):
                mark += "  ← openai.yaml に display_name がある"
                over = 1
        elif target_label == "opencode":
            if is_manual:
                if not has_opencode_autoinvoke_false(fm):
                    mark += "  ← metadata に opencode/autoinvoke: false がない"
                    over = 1
            elif any(OPENCODE_AUTOINVOKE_FALSE_ANY_RE.match(line) for line in fm):
                mark += "  ← auto スキルに opencode/autoinvoke: false がある"
                over = 1
        print(f"{kind:<6s} {len(desc):3d}/{limit}  {name}{mark}")

agent_context = 0
claude_agents_dir = repo_root / "dist/claude-code/agents"
for path in sorted(claude_agents_dir.glob("*.md"), key=lambda p: str(p)) if claude_agents_dir.is_dir() else ():
    if not path.is_file():
        continue
    file_name = path.stem
    fm = extract_frontmatter(path)
    desc = fm_value(fm, "description")
    agent_name = fm_value(fm, "name")
    model = fm_value(fm, "model")
    agent_context += len(desc)
    mark = ""
    if len(desc) > MANUAL_LIMIT:
        mark += "  ← 上限超え（警告）"
        warn = 1
    if agent_name != file_name:
        mark += f"  ← name（{agent_name or 'なし'}）がファイル名と違う"
        over = 1
    if file_name == "followup-reviewer":
        if model != "inherit":
            mark += f"  ← followup-reviewer の model は inherit にしてください（{model or 'なし'}）"
            over = 1
    elif not CLAUDE_MODEL_RE.match(model):
        mark += f"  ← model がフルのモデル ID ではない（{model or 'なし'}）"
        over = 1
    print(f"{'agent':<6s} {len(desc):3d}/{MANUAL_LIMIT}  claude-agent/{file_name}{mark}")

codex_agent_context = 0
codex_agents_dir = repo_root / "dist/codex/agents"
for path in sorted(codex_agents_dir.glob("*.toml"), key=lambda p: str(p)) if codex_agents_dir.is_dir() else ():
    if not path.is_file():
        continue
    file_name = path.stem
    try:
        with path.open("rb") as stream:
            data = tomllib.load(stream)
    except tomllib.TOMLDecodeError as exc:
        print(f"エラー: {path} の TOML 解析に失敗しました: {exc}", file=sys.stderr)
        sys.exit(1)
    agent_name = str(data.get("name", "")).replace("\r", " ").replace("\n", " ")
    model = str(data.get("model", "")).replace("\r", " ").replace("\n", " ")
    desc = str(data.get("description", "")).replace("\r", " ").replace("\n", " ")
    codex_agent_context += len(desc)
    mark = ""
    if len(desc) > MANUAL_LIMIT:
        mark += "  ← 上限超え（警告）"
        warn = 1
    if agent_name != file_name:
        mark += f"  ← name（{agent_name or 'なし'}）がファイル名と違う"
        over = 1
    if file_name == "followup-reviewer":
        if model:
            mark += f"  ← followup-reviewer の model は未設定（親継承）にしてください（{model}）"
            over = 1
    elif not CODEX_MODEL_RE.match(model):
        mark += f"  ← model がフルのモデル ID ではない（{model or 'なし'}）"
        over = 1
    print(f"{'agent':<6s} {len(desc):3d}/{MANUAL_LIMIT}  codex-agent/{file_name}{mark}")

antigravity_agent_context = 0
ag_agents_dir = repo_root / "dist/antigravity/agents"
for path in sorted(ag_agents_dir.glob("*.md"), key=lambda p: str(p)) if ag_agents_dir.is_dir() else ():
    if not path.is_file():
        continue
    file_name = path.stem
    fm = extract_frontmatter(path)
    desc = fm_value(fm, "description")
    agent_name = fm_value(fm, "name")
    model = fm_value(fm, "model")
    subagent_flag = fm_value(fm, "subagent")
    main_agent_flag = fm_value(fm, "mainAgent")
    antigravity_agent_context += len(desc)
    mark = ""
    if len(desc) > MANUAL_LIMIT:
        mark += "  ← 上限超え（警告）"
        warn = 1
    if agent_name != file_name:
        mark += f"  ← name（{agent_name or 'なし'}）がファイル名と違う"
        over = 1
    if file_name == "followup-reviewer":
        if model != "inherit":
            mark += f"  ← followup-reviewer の model は inherit にしてください（{model or 'なし'}）"
            over = 1
    elif not ANTIGRAVITY_MODEL_RE.match(model):
        mark += f"  ← model が Antigravity のモデルティアではない（{model or 'なし'}）"
        over = 1
    if subagent_flag != "true":
        mark += f"  ← subagent が true ではない（{subagent_flag or 'なし'}）"
        over = 1
    if main_agent_flag != "false":
        mark += f"  ← mainAgent が false ではない（{main_agent_flag or 'なし'}）"
        over = 1
    print(f"{'agent':<6s} {len(desc):3d}/{MANUAL_LIMIT}  antigravity-agent/{file_name}{mark}")

opencode_allowed_agents = {
    "delegate-checker",
    "delegate-explorer",
    "delegate-implementer",
    "followup-reviewer",
}
opencode_agent_context = 0
opencode_agents_dir = repo_root / "dist/opencode/agents"
for path in sorted(opencode_agents_dir.glob("*.md"), key=lambda p: str(p)) if opencode_agents_dir.is_dir() else ():
    if not path.is_file():
        continue
    file_name = path.stem
    fm = extract_frontmatter(path)
    desc = fm_value(fm, "description")
    agent_name = fm_value(fm, "name")
    model = fm_value(fm, "model")
    mode = fm_value(fm, "mode")
    opencode_agent_context += len(desc)
    mark = ""
    if len(desc) > MANUAL_LIMIT:
        mark += "  ← 上限超え（警告）"
        warn = 1
    if agent_name != file_name:
        mark += f"  ← name（{agent_name or 'なし'}）がファイル名と違う"
        over = 1
    if mode != "subagent":
        mark += f"  ← mode が subagent ではない（{mode or 'なし'}）"
        over = 1
    if file_name not in opencode_allowed_agents:
        mark += "  ← OpenCode で許可されていないエージェント名です"
        over = 1
    if model:
        mark += f"  ← OpenCode サブエージェントの model は未設定（親継承）にしてください（{model}）"
        over = 1
    print(f"{'agent':<6s} {len(desc):3d}/{MANUAL_LIMIT}  opencode-agent/{file_name}{mark}")

print(
    f"自動選択用 description の合計: Claude {claude_context} 文字 / Codex {codex_context} 文字 / "
    f"Antigravity {antigravity_context} 文字 / OpenCode {opencode_context} 文字 / "
    f"Claude のサブエージェント {agent_context} 文字 / "
    f"Codex のサブエージェント {codex_agent_context} 文字 / "
    f"Antigravity のサブエージェント {antigravity_agent_context} 文字 / "
    f"OpenCode のサブエージェント {opencode_agent_context} 文字"
)

if strict and warn:
    over = 1
sys.exit(over)
PY
