#!/usr/bin/env python3
"""共通原稿と対象製品の定義から dist を生成・照合する（保守用）。"""
import argparse
import ast
import filecmp
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

try:
    import tomllib
except ImportError:
    sys.exit("配布物の生成・照合には Python 3.11 以降を使ってください。")

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from review_providers import (
    EFFORTS,
    EFFORT_TIERS,
    INPUT_EFFORT_TIERS,
    REVIEWER_EFFORT_TABLE,
    REVIEWER_SPECS,
    resolve_root_family,
)

DIST = ROOT / "dist"
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
FORBIDDEN_AGENT_POLICY_KEYS = frozenset({"model", "effort", "model_reasoning_effort"})
FORBIDDEN_AGENT_MD_KEY_RE = re.compile(r'^["\']?(model|effort|model_reasoning_effort)["\']?\s*:')
AGENT_PLACEHOLDER_RE = re.compile(r"\{\{agent_(model|effort):([a-z0-9-]+)\}\}")
AGENT_PLACEHOLDER_LEFTOVER_RE = re.compile(r"\{\{agent[-_]")
AGENT_PLACEHOLDER_LEFTOVER_BYTES_RE = re.compile(rb"\{\{agent[-_]")
CLAUDE_AGENT_EFFORTS = frozenset({"low", "medium", "high", "xhigh", "max"})
ANTIGRAVITY_AGENT_MODELS = frozenset({"flash_lite", "flash", "pro"})
CLAUDE_AGENT_MODEL_RE = re.compile(r"^claude-[a-z0-9-]+$")
CODEX_AGENT_MODEL_RE = re.compile(r"^gpt-[a-z0-9.-]+$")
RESOURCE_DIRS = ("scripts", "references", "assets")
SLOT = "{{execution}}"
FORBIDDEN_PLACEHOLDERS = (
    "<このスキル>",
    "<当該スキル>",
    "<スキルの実体>",
    "<review.py>",
    "<workflow.py>",
    "$SKILL_DIR",
)
BAD_RELATIVE_SCRIPT_RE = re.compile(r"(?:<[^>\n]+>|\$[A-Za-z_][A-Za-z0-9_]*|\.\.?)/scripts/")
BACKTICK_REFERENCE_RE = re.compile(r"`(?:(?:\.\./)+[a-z0-9-]+/)?references/[a-zA-Z0-9_.-]+\.md`")
ENV_VAR_RE = re.compile(r"[A-Z][A-Z0-9_]*_(?:HOME|CONFIG_DIR)")
LOCATION_PATH_RE = re.compile(r"\.?[a-z][a-z0-9-]*(?:/\.?[a-z][a-z0-9-]*)*")
RULES_SUBDIR_RE = re.compile(r"\.?[A-Za-z0-9][A-Za-z0-9_.-]*(?:/\.?[A-Za-z0-9][A-Za-z0-9_.-]*)*")
CLI_COMMANDS = {
    "scripts/review.py": "agent-skills review",
    "scripts/omni_review.py": "agent-skills configure-reviews",
    "scripts/worktree.py": "agent-skills worktree",
    "scripts/check_skills.py": "agent-skills check-skills",
    "scripts/update.sh": "agent-skills update-skills",
    "scripts/github-todo.sh": "agent-skills list-github-todos",
    "scripts/git-pr-state.sh": "agent-skills git-pr-state",
    "scripts/new-rename-files-run.sh": "agent-skills rename-run",
}
CLI_FALLBACK_ALLOWED = {
    "check-skills": {"scripts/check_skills.py"},
    "update-skills": {"scripts/update.sh"},
}
CLI_SHARED_ASSET_SKILLS = ("configure-reviews", "review-plan", "review-changes", "review-architecture")
CLI_FORBIDDEN_SYNTAX_RE = re.compile(
    r"&&|\|\||;|\||[<>]|`|\$\(|\$\{|\$[A-Za-z_@*#?0-9]|\{[^}\s]*,[^}\s]*\}|&\s*$"
)


def load_python_constant(path: Path, name: str, expected_type: type):
    """指定 Python ファイルのトップレベル定数を AST から安全に読み取る。"""
    if not path.is_file():
        raise ValueError(f"参照ファイルが見つかりません: {path}")
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == name:
                    value = ast.literal_eval(node.value)
                    if isinstance(value, expected_type):
                        return value
    raise ValueError(f"{path}: {name} 定義が見つかりません")


def load_dispatch_subcommands():
    """scripts/agent-skills-dispatch.py の SUBCOMMANDS 定義を AST から安全に読み取る。"""
    return load_python_constant(ROOT / "scripts/agent-skills-dispatch.py", "SUBCOMMANDS", dict)


def commands_list(value, label):
    if (
        not isinstance(value, list)
        or not all(isinstance(s, str) and s.strip() and "\n" not in s and s.startswith("scripts/") for s in value)
    ):
        raise ValueError(f"{label}: scripts/ で始まる 1 行文字列の配列が必要です")
    if len(value) != len(set(value)):
        raise ValueError(f"{label}: コマンドが重複しています")
    return value


def names(value, label):
    if not isinstance(value, list) or not all(isinstance(s, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", s) for s in value):
        raise ValueError(f"{label}: ファイル名またはスキル名の配列が必要です")
    return value


def read_toml(path):
    with path.open("rb") as source:
        return tomllib.load(source)


def definition(path):
    parts = path.read_text(encoding="utf-8").split("+++\n", 2)
    if len(parts) != 3 or parts[0]:
        raise ValueError(f"{path}: +++ で囲んだ TOML ヘッダーが必要です")
    meta = tomllib.loads(parts[1])
    if meta.get("name") != path.parent.name or not NAME.fullmatch(path.parent.name):
        raise ValueError(f"{path}: フォルダ名と name が一致しません")
    if meta.get("invocation") not in {"auto", "manual"}:
        raise ValueError(f"{path}: invocation は auto または manual です")
    return meta, parts[2].strip()


def yaml_string(value):
    return json.dumps(value, ensure_ascii=False)


def make_header(meta, options, kind, *, strict=False):
    name = meta["name"]
    desc = options.get("description", meta["description"])
    limit = 120 if meta["invocation"] == "manual" else 200
    if not isinstance(desc, str) or not desc.strip() or "\n" in desc:
        raise ValueError(f"{name}: description を非空の1行文字列で指定してください")
    if len(desc) > limit:
        warn_or_raise(f"{name}: description が目安（{limit}文字）を超えています（{len(desc)}文字）", strict)
    header = ["---", f"name: {name}", "description: " + yaml_string(desc)]
    ui = None
    if kind in {"claude-code", "antigravity"}:
        if meta["invocation"] == "manual":
            header.append("disable-model-invocation: true")
        if kind == "antigravity":
            return "\n".join([*header, "---", ""]), None
        for key in ("argument-hint", "allowed-tools"):
            if key in options:
                value = options[key]
                if isinstance(value, list):
                    header.append(key + ":")
                    header.extend("  - " + yaml_string(entry) for entry in value)
                else:
                    header.append(f"{key}: " + yaml_string(value))
    elif kind == "codex":
        short = options["short_description"]
        prompt = options["default_prompt"]
        if not short.strip() or not re.search(r"\$" + re.escape(name) + r"(?![a-z0-9-])", prompt):
            raise ValueError(f"{name}: short_description とスキル名を含む default_prompt が必要です")
        ui = "interface:\n  short_description: " + yaml_string(short) + "\n  default_prompt: " + yaml_string(prompt) + "\n"
        implicit = "true" if meta["invocation"] == "auto" else "false"
        ui += f"\npolicy:\n  allow_implicit_invocation: {implicit}\n"
    elif kind == "agent-skills":
        if meta["invocation"] == "manual":
            raise ValueError(f"{name}: この配布形式では明示指定専用を設定できません")
    else:
        raise ValueError(f"未対応の配布形式: {kind}")
    return "\n".join([*header, "---", ""]), ui


def regular_files(directory):
    if directory.is_symlink():
        raise ValueError(f"シンボリックリンクのディレクトリは扱えません: {directory}")
    if directory.exists() and not directory.is_dir():
        raise ValueError(f"ディレクトリが必要です: {directory}")
    for path in sorted(directory.rglob("*")):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError(f"配布には実ファイルを使ってください: {path}")
        if path.is_file():
            yield path


def _validate_source_and_dest(source, dest):
    if dest.exists():
        raise ValueError(f"{dest}: 資材の配布先が重複しています（{source}）")
    if source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to(ROOT):
        raise ValueError(f"配布する実ファイルがありません: {source}")


def copy_file(source, dest):
    _validate_source_and_dest(source, dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest)
    dest.chmod(0o755 if source.stat().st_mode & 0o111 else 0o644)


def _validate_policy_model_effort(fmt, model, effort, label):
    if fmt == "claude-code":
        if not isinstance(model, str) or not CLAUDE_AGENT_MODEL_RE.fullmatch(model):
            raise ValueError(f"{label}: claude-code の model が不正です: {model!r}")
        if not isinstance(effort, str) or effort not in CLAUDE_AGENT_EFFORTS:
            raise ValueError(f"{label}: claude-code の effort が不正です: {effort!r}")
    elif fmt == "codex":
        if not isinstance(model, str) or not CODEX_AGENT_MODEL_RE.fullmatch(model):
            raise ValueError(f"{label}: codex の model が不正です: {model!r}")
        if not isinstance(effort, str) or effort not in set(EFFORTS):
            raise ValueError(f"{label}: codex の effort が不正です: {effort!r}")
    elif fmt == "antigravity":
        if not isinstance(model, str) or model not in ANTIGRAVITY_AGENT_MODELS:
            raise ValueError(f"{label}: antigravity の model が不正です: {model!r}")
        if effort is not None:
            raise ValueError(f"{label}: antigravity では effort を指定できません")
    else:
        raise ValueError(f"{label}: エージェントポリシー未対応の配布形式です: {fmt}")


def _parse_fixed_policy(role, agent, fmt, entry, label):
    unknown_keys = set(entry.keys()) - {"agent", "mode", "model", "effort"}
    if unknown_keys:
        raise ValueError(f"{label}: mode=fixed に不要なキーがあります: {sorted(unknown_keys)}")
    if "model" not in entry:
        raise ValueError(f"{label}: mode=fixed には model が必要です")
    if fmt == "antigravity" and "effort" in entry:
        raise ValueError(f"{label}: antigravity では effort を指定できません")
    if fmt in {"claude-code", "codex"} and "effort" not in entry:
        raise ValueError(f"{label}: {fmt} の mode=fixed には effort が必要です")
    model = entry["model"]
    effort = entry.get("effort")
    _validate_policy_model_effort(fmt, model, effort, label)
    return {"role": role, "agent": agent, "mode": "fixed", "model": model, "effort": effort}


def _parse_inherit_policy(role, agent, fmt, entry, label):
    if set(entry.keys()) != {"agent", "mode"}:
        raise ValueError(f"{label}: mode=inherit では agent と mode のみ指定できます")
    if fmt not in {"claude-code", "codex", "antigravity"}:
        raise ValueError(f"{label}: エージェントポリシー未対応の配布形式です: {fmt}")
    return {"role": role, "agent": agent, "mode": "inherit", "model": None, "effort": None}


def _parse_root_mapped_policy(role, target_id, agent, fmt, entry, effort_tiers_set, label):
    if set(entry.keys()) != {"agent", "mode", "reviewer", "default_tier"}:
        raise ValueError(f"{label}: mode=root_mapped では agent, mode, reviewer, default_tier が必須です")
    if fmt not in {"claude-code", "codex"}:
        raise ValueError(f"{label}: mode=root_mapped は claude-code / codex のみ対応しています")
    reviewer = entry["reviewer"]
    default_tier = entry["default_tier"]
    if not isinstance(reviewer, str) or reviewer not in REVIEWER_SPECS or reviewer not in REVIEWER_EFFORT_TABLE:
        raise ValueError(f"{label}: 不正な reviewer です: {reviewer!r}")
    if REVIEWER_SPECS[reviewer].native_product != target_id:
        raise ValueError(f"{label}: reviewer '{reviewer}' の native_product が '{target_id}' と一致しません")
    if agent != f"{reviewer}-reviewer":
        raise ValueError(f"{label}: agent 名は '{reviewer}-reviewer' にしてください")
    expected_tier = INPUT_EFFORT_TIERS[resolve_root_family(target_id)]["high"]
    if not isinstance(default_tier, str) or default_tier not in effort_tiers_set or default_tier != expected_tier:
        raise ValueError(
            f"{label}: default_tier は '{expected_tier}' と一致させてください（指定={default_tier!r}）"
        )
    tier_models = {cell.model for cell in REVIEWER_EFFORT_TABLE[reviewer].values()}
    if tier_models != {REVIEWER_SPECS[reviewer].base_model}:
        raise ValueError(f"{label}: REVIEWER_EFFORT_TABLE[{reviewer}] の model が base_model と一致しません")
    resolved = REVIEWER_EFFORT_TABLE[reviewer][default_tier]
    _validate_policy_model_effort(fmt, resolved.model, resolved.effort, label)
    return {
        "role": role,
        "agent": agent,
        "mode": "root_mapped",
        "reviewer": reviewer,
        "default_tier": default_tier,
        "model": resolved.model,
        "effort": resolved.effort,
    }


def load_agent_policies(targets):
    """targets/agent-policies.toml を検証して読み込み、製品別・エージェント別辞書を返す。"""
    policy_path = ROOT / "targets/agent-policies.toml"
    if policy_path.is_symlink() or not policy_path.is_file():
        raise ValueError(f"エージェントポリシーマニフェストは実ファイルで配置してください: {policy_path}")
    try:
        data = read_toml(policy_path)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{policy_path}: TOML の解析に失敗しました: {exc}") from exc
    if set(data.keys()) != {"roles"} or not isinstance(data.get("roles"), dict) or not data["roles"]:
        raise ValueError(f"{policy_path}: トップレベルには空でない roles テーブルのみを指定してください")

    by_target = {target_id: {} for target_id in targets}
    effort_tiers_set = set(EFFORT_TIERS)
    for role, entries in data["roles"].items():
        if not NAME.fullmatch(role):
            raise ValueError(f"{policy_path}: 不正な role 名です: {role}")
        if not isinstance(entries, dict) or not entries:
            raise ValueError(f"{policy_path}: roles.{role} には空でない製品定義が必要です")
        unknown_targets = set(entries.keys()) - set(targets.keys())
        if unknown_targets:
            raise ValueError(f"{policy_path}: roles.{role} に未登録の製品があります: {sorted(unknown_targets)}")

        role_modes = set()
        for target_id, entry in entries.items():
            label = f"{policy_path}: roles.{role}.{target_id}"
            if not isinstance(entry, dict):
                raise ValueError(f"{label}: テーブルが必要です")
            mode = entry.get("mode")
            if mode not in {"fixed", "inherit", "root_mapped"}:
                raise ValueError(f"{label}: mode は fixed / inherit / root_mapped のいずれかです: {mode!r}")
            role_modes.add(mode)

            agent = entry.get("agent")
            if not isinstance(agent, str) or not NAME.fullmatch(agent):
                raise ValueError(f"{label}: 不正な agent 名です: {agent!r}")
            if agent in by_target[target_id]:
                raise ValueError(f"{label}: 製品 '{target_id}' 内で agent '{agent}' が重複しています")
            if (agent == "followup-reviewer") != (mode == "inherit"):
                raise ValueError(f"{label}: followup-reviewer と mode=inherit は1対1で一致させてください")

            fmt = targets[target_id]["format"]
            if mode == "fixed":
                policy = _parse_fixed_policy(role, agent, fmt, entry, label)
            elif mode == "inherit":
                policy = _parse_inherit_policy(role, agent, fmt, entry, label)
            else:
                policy = _parse_root_mapped_policy(role, target_id, agent, fmt, entry, effort_tiers_set, label)
            by_target[target_id][agent] = policy

        if len(role_modes) != 1:
            raise ValueError(f"{policy_path}: roles.{role} 内で mode が混在しています: {sorted(role_modes)}")

    expected_native = {
        (spec.native_product, reviewer)
        for reviewer, spec in REVIEWER_SPECS.items()
        if spec.native_product in targets
    }
    registered_native = {
        (target_id, policy["reviewer"])
        for target_id, agent_map in by_target.items()
        for policy in agent_map.values()
        if policy["mode"] == "root_mapped"
    }
    if expected_native != registered_native:
        missing = sorted(expected_native - registered_native)
        extra = sorted(registered_native - expected_native)
        raise ValueError(
            f"{policy_path}: REVIEWER_SPECS のネイティブ担当と root_mapped 登録が一致しません "
            f"(不足={missing}, 余剰={extra})"
        )
    return by_target


def agent_source_files(agents_dir, kind):
    """agents/ ディレクトリ直下の実ファイルを列挙し、形式・安全性を検証する。"""
    if agents_dir.is_symlink():
        raise ValueError(f"シンボリックリンクのディレクトリは扱えません: {agents_dir}")
    if not agents_dir.exists():
        return []
    if not agents_dir.is_dir():
        raise ValueError(f"ディレクトリが必要です: {agents_dir}")
    expected_ext = ".toml" if kind == "codex" else ".md"
    files = []
    for entry in sorted(agents_dir.iterdir(), key=lambda p: p.name):
        if entry.name.startswith(".") or entry.name == "__pycache__":
            continue
        if any(char in entry.name for char in "\t\r\n"):
            raise ValueError(f"TSV の区切り文字は配布パスに使えません: {entry}")
        if entry.is_symlink() or not entry.is_file():
            raise ValueError(f"エージェント定義は直下の通常ファイルのみにしてください: {entry}")
        if entry.suffix != expected_ext:
            raise ValueError(f"{agents_dir}: 期待される拡張子 '{expected_ext}' ではありません: {entry.name}")
        files.append(entry)
    return files


def _decode_yaml_single_line(raw_value, source):
    if raw_value.startswith('"'):
        try:
            decoded = json.loads(raw_value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{source}: description の二重引用文字列が不正です: {exc}") from exc
        if not isinstance(decoded, str):
            raise ValueError(f"{source}: description は文字列にしてください")
        return decoded
    if raw_value.startswith("'"):
        if not re.fullmatch(r"'(?:[^']|'')*'", raw_value):
            raise ValueError(f"{source}: description の単一引用文字列が不正です")
        return raw_value[1:-1].replace("''", "'")
    return raw_value


def _render_markdown_agent(source, text, kind, policy, *, strict=False):
    lines = text.splitlines(keepends=True)
    if not lines or lines[0] != "---\n":
        raise ValueError(f"{source}: 先頭に --- の YAML frontmatter が必要です")
    close_idx = None
    for idx in range(1, len(lines)):
        if lines[idx] in ("---\n", "---"):
            close_idx = idx
            break
    if close_idx is None:
        raise ValueError(f"{source}: frontmatter を閉じる --- がありません")

    fm_lines = lines[1:close_idx]
    rest_lines = lines[close_idx:]
    stem = source.stem
    name_values = []
    desc_indices = []
    subagent_values = []
    main_agent_values = []
    for idx, raw_line in enumerate(fm_lines):
        stripped_nl = raw_line.rstrip("\n")
        if not stripped_nl or raw_line.startswith((" ", "\t")) or stripped_nl.startswith("#"):
            continue
        if stripped_nl != stripped_nl.rstrip(" \t"):
            raise ValueError(f"{source}: frontmatter 行に行末空白を入れないでください: {stripped_nl!r}")
        if stripped_nl.startswith("?") and (len(stripped_nl) == 1 or stripped_nl[1] in (" ", "\t")):
            raise ValueError(f"{source}: frontmatter で YAML 明示キー表記 '?' は使えません")
        forbidden = FORBIDDEN_AGENT_MD_KEY_RE.match(stripped_nl)
        if forbidden:
            raise ValueError(f"{source}: ソースエージェント定義に '{forbidden.group(1)}' を直書きしないでください")
        key_match = re.match(r"^([A-Za-z0-9_-]+)\s*:(.*)$", stripped_nl)
        if not key_match:
            raise ValueError(f"{source}: frontmatter のトップレベルキーは引用なしの識別子で記述してください: {stripped_nl!r}")
        key_name, raw_rest = key_match.group(1), key_match.group(2)
        if key_name == "name":
            name_values.append(raw_rest.strip())
        elif key_name == "description":
            desc_indices.append(idx)
        elif key_name == "subagent":
            subagent_values.append(raw_rest.strip())
        elif key_name == "mainAgent":
            main_agent_values.append(raw_rest.strip())

    if name_values != [stem]:
        raise ValueError(f"{source}: frontmatter に name: {stem} がちょうど 1 行必要です")
    if len(desc_indices) != 1:
        raise ValueError(f"{source}: frontmatter に description: 行がちょうど 1 行必要です")
    if kind == "antigravity" and (subagent_values != ["true"] or main_agent_values != ["false"]):
        raise ValueError(f"{source}: Antigravity サブエージェントには subagent: true と mainAgent: false がちょうど 1 行ずつ必要です")

    desc_idx = desc_indices[0]
    desc_line = fm_lines[desc_idx]
    raw_desc = desc_line.rstrip("\n")[len("description:"):].strip()
    if not raw_desc or raw_desc[0] in ("|", ">", "#"):
        raise ValueError(f"{source}: description は非空の単一行で指定してください")
    next_idx = desc_idx + 1
    while next_idx < len(fm_lines) and not fm_lines[next_idx].strip():
        next_idx += 1
    if next_idx < len(fm_lines) and fm_lines[next_idx].startswith((" ", "\t")):
        raise ValueError(f"{source}: description を複数行に分割しないでください")
    desc_text = _decode_yaml_single_line(raw_desc, source)
    if not desc_text.strip() or "\n" in desc_text or "\r" in desc_text:
        raise ValueError(f"{source}: description は非空・単一行にしてください")
    if len(desc_text) > 120:
        warn_or_raise(f"{source}: description が目安（120文字）を超えています（{len(desc_text)}文字）", strict)

    if policy["mode"] == "inherit":
        inserted = ["model: inherit\n"]
    elif kind == "claude-code":
        inserted = [f"model: {policy['model']}\n", f"effort: {policy['effort']}\n"]
    elif kind == "antigravity":
        inserted = [f"model: {policy['model']}\n"]
    else:
        raise ValueError(f"{source}: 未対応の Markdown 形式です: {kind}")

    new_fm = [*fm_lines[: desc_idx + 1], *inserted, *fm_lines[desc_idx + 1 :]]
    return "".join([lines[0], *new_fm, *rest_lines])


def _find_codex_description_line(lines, source):
    """複数行文字列外かつ最初の [table] より前にあるトップレベル単一行 description 行の添字を返す。"""
    multiline_delim = None
    found = []
    for idx, line in enumerate(lines):
        if multiline_delim is None:
            if line.lstrip(" \t").startswith("["):
                break
            if re.match(r'^description\s*=\s*"(?:[^"\\]|\\.)*"\s*(?:#.*)?$', line.rstrip("\r\n")):
                found.append(idx)
        i = 0
        n = len(line)
        in_single = None
        while i < n:
            if multiline_delim is not None:
                if multiline_delim == '"""' and line[i] == "\\":
                    i += 2
                    continue
                if line.startswith(multiline_delim, i):
                    q = multiline_delim[0]
                    j = i + 3
                    while j < n and line[j] == q and j - i < 5:
                        j += 1
                    i = j
                    multiline_delim = None
                    continue
                i += 1
            elif in_single is not None:
                if in_single == '"' and line[i] == "\\":
                    i += 2
                    continue
                if line[i] == in_single:
                    in_single = None
                i += 1
            else:
                ch = line[i]
                if ch == "#":
                    break
                if line.startswith('"""', i):
                    multiline_delim = '"""'
                    i += 3
                elif line.startswith("'''", i):
                    multiline_delim = "'''"
                    i += 3
                elif ch in ('"', "'"):
                    in_single = ch
                    i += 1
                else:
                    i += 1
    if len(found) != 1:
        raise ValueError(
            f"{source}: 最初の [table] より前にトップレベル単一行の description = \"...\" がちょうど 1 行必要です"
        )
    return found[0]


def _collect_forbidden_toml_keys(mapping):
    found = set()
    for key, value in mapping.items():
        if key in FORBIDDEN_AGENT_POLICY_KEYS:
            found.add(key)
        if isinstance(value, dict):
            found.update(_collect_forbidden_toml_keys(value))
    return found


def _render_codex_agent(source, text, policy, *, strict=False):
    try:
        pre_parsed = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{source}: TOML の解析に失敗しました: {exc}") from exc
    forbidden = _collect_forbidden_toml_keys(pre_parsed)
    if forbidden:
        raise ValueError(f"{source}: ソースエージェント定義に {sorted(forbidden)} を直書きしないでください")
    stem = source.stem
    if pre_parsed.get("name") != stem:
        raise ValueError(f"{source}: name はファイル名 '{stem}' と一致させてください")
    desc = pre_parsed.get("description")
    if not isinstance(desc, str) or not desc.strip() or "\n" in desc or "\r" in desc:
        raise ValueError(f"{source}: description は非空・単一行の文字列にしてください")
    if len(desc) > 120:
        warn_or_raise(f"{source}: description が目安（120文字）を超えています（{len(desc)}文字）", strict)

    if policy["mode"] == "inherit":
        rendered_text = text
        expected_dict = pre_parsed
    else:
        lines = text.splitlines(keepends=True)
        desc_idx = _find_codex_description_line(lines, source)
        nl = "\r\n" if lines[desc_idx].endswith("\r\n") else "\n"
        inserted = [
            f"model = {json.dumps(policy['model'], ensure_ascii=False)}{nl}",
            f"model_reasoning_effort = {json.dumps(policy['effort'], ensure_ascii=False)}{nl}",
        ]
        new_lines = [*lines[: desc_idx + 1], *inserted, *lines[desc_idx + 1 :]]
        rendered_text = "".join(new_lines)
        expected_dict = {**pre_parsed, "model": policy["model"], "model_reasoning_effort": policy["effort"]}

    try:
        post_parsed = tomllib.loads(rendered_text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{source}: モデル情報注入後の TOML 解析に失敗しました: {exc}") from exc
    if post_parsed != expected_dict:
        raise ValueError(f"{source}: モデル情報注入後の TOML 内容が期待と一致しません")
    return rendered_text


def render_agents(target, native, output, target_policies, *, strict=False):
    """agents/ 配下のソース定義を検査し、agent-policies.toml の定義を注入して出力する。"""
    kind = target["format"]
    agents_dir = native / "agents"
    sources = agent_source_files(agents_dir, kind)
    source_by_stem = {p.stem: p for p in sources}
    source_stems = set(source_by_stem.keys())
    policy_stems = set(target_policies.keys())
    if source_stems != policy_stems:
        unregistered = sorted(source_stems - policy_stems)
        missing = sorted(policy_stems - source_stems)
        raise ValueError(
            f"{agents_dir}: エージェント定義と agent-policies.toml が一致しません "
            f"(未登録={unregistered}, ソース欠損={missing})"
        )

    if not source_by_stem:
        return

    dest_dir = output / "agents"
    dest_dir.mkdir(parents=True, exist_ok=True)
    for stem, source in sorted(source_by_stem.items()):
        dest = dest_dir / source.name
        _validate_source_and_dest(source, dest)
        try:
            text = source.read_bytes().decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError(f"{source}: UTF-8 として読み取れません: {exc}") from exc
        if "\r" in text:
            raise ValueError(f"{source}: エージェント定義の改行コードは LF に統一してください")
        policy = target_policies[stem]
        if kind == "codex":
            rendered = _render_codex_agent(source, text, policy, strict=strict)
        else:
            rendered = _render_markdown_agent(source, text, kind, policy, strict=strict)
        dest.write_bytes(rendered.encode("utf-8"))
        dest.chmod(0o755 if source.stat().st_mode & 0o111 else 0o644)


def expand_agent_placeholders(text, target_policies, allowed_agents, label):
    """execution.md 内の {{agent_model:<name>}} / {{agent_effort:<name>}} を展開する。"""
    def replace(match):
        field, agent = match.group(1), match.group(2)
        if agent not in target_policies:
            raise ValueError(f"{label}: agent-policies.toml に未登録のエージェントです: {agent}")
        if agent not in allowed_agents:
            raise ValueError(f"{label}: settings.toml の agents に宣言されていないエージェントです: {agent}")
        policy = target_policies[agent]
        if policy["mode"] == "inherit":
            raise ValueError(f"{label}: mode=inherit のエージェントに {match.group(0)} は使えません")
        value = policy[field]
        if value is None:
            raise ValueError(f"{label}: エージェント '{agent}' には {field} が定義されていません")
        return value

    expanded = AGENT_PLACEHOLDER_RE.sub(replace, text)
    leftover = AGENT_PLACEHOLDER_LEFTOVER_RE.search(expanded)
    if leftover:
        raise ValueError(f"{label}: 未展開または不正なエージェントプレースホルダが残っています: {leftover.group(0)}")
    return expanded


def copy_resources(directory, destination):
    for file in regular_files(directory):
        relative = file.relative_to(directory)
        if any(char in str(relative) for char in "\t\r\n"):
            raise ValueError(f"TSV の区切り文字は配布パスに使えません: {file}")
        if "__pycache__" not in relative.parts and not any(part.startswith(".") for part in relative.parts):
            copy_file(file, destination / relative)


def warn_or_raise(message, strict):
    if strict:
        raise ValueError(message)
    print(f"警告: {message}", file=sys.stderr)


def validate_cli_markdown(text, label, allowed_direct_scripts=(), *, strict=False):
    """cli_host_commands 対象文書で旧ホスト直接参照とプレフィックス承認阻害構文を検査する。"""
    allowed = set(allowed_direct_scripts)
    for script_rel in CLI_COMMANDS:
        if script_rel in allowed:
            continue
        pattern = r"(?<![A-Za-z0-9_./-])" + re.escape(script_rel) + r"(?![A-Za-z0-9_.-])"
        if re.search(pattern, text):
            raise ValueError(f"{label}: CLI 移行済みのためホストスクリプト直接参照 '{script_rel}' を使わないでください")

    in_fence = False
    fence_marker = ""
    pending = ""
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if not in_fence:
            match = re.match(r"^(`{3,}|~{3,})", stripped)
            if match:
                in_fence = True
                fence_marker = match.group(1)[0] * len(match.group(1))
                pending = ""
            continue
        if stripped.startswith(fence_marker) and set(stripped) == {fence_marker[0]}:
            if pending:
                _check_cli_command_line(pending, label, strict=strict)
                pending = ""
            in_fence = False
            fence_marker = ""
            continue
        if stripped.endswith("\\") and not stripped.endswith("\\\\"):
            pending = (pending + " " + stripped[:-1].rstrip()).strip()
            continue
        logical = (pending + " " + stripped).strip() if pending else stripped
        pending = ""
        if logical:
            _check_cli_command_line(logical, label, strict=strict)
    if pending:
        _check_cli_command_line(pending, label, strict=strict)


def _strip_optional_bracket_pipes(line):
    """[opt1 | opt2] 形式のヘルプ排他表記内の ' | ' だけを空白に置換する。"""
    result = []
    depth = 0
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if ch == "[":
            depth += 1
            result.append(ch)
            i += 1
        elif ch == "]" and depth > 0:
            depth -= 1
            result.append(ch)
            i += 1
        elif depth > 0 and line[i : i + 3] == " | ":
            result.append("   ")
            i += 3
        else:
            result.append(ch)
            i += 1
    return "".join(result)


def _check_cli_command_line(line, label, *, strict=False):
    if line.startswith("#"):
        return
    if not re.search(r"(?<![A-Za-z0-9_.-])agent-skills(?![A-Za-z0-9_.-])", line):
        return
    first_token = line.split(None, 1)[0]
    if first_token != "agent-skills":
        warn_or_raise(
            f"{label}: agent-skills 呼び出し行は先頭を 'agent-skills' にしてください（ラッパーや変数代入不可）: {line}",
            strict,
        )
        return
    cleaned = re.sub(r"<[^>\s]+>", "PLACEHOLDER", line)
    cleaned = _strip_optional_bracket_pipes(cleaned)
    bad = CLI_FORBIDDEN_SYNTAX_RE.search(cleaned)
    if bad:
        warn_or_raise(
            f"{label}: プレフィックス承認を阻害する構文 '{bad.group(0)}' が agent-skills 呼び出し行に含まれています: {line}",
            strict,
        )


def render_execution(body, name, target_config, target, kind, execution, host_cmds, target_policies, allowed_agents=(), *, strict=False):
    """execution.md の規約を検査し、{{execution}} スロットへ差し込んだ本文を返す。"""
    lines = body.splitlines()
    slots = lines.count(SLOT)
    if slots != int(execution.is_file()) or body.count(SLOT) != slots:
        raise ValueError(f"{name}/{target.name}: 実行章と原稿の {SLOT} を1対1で指定してください")
    if not slots:
        return body
    if lines[-1] != SLOT:
        raise ValueError(f"{name}: {SLOT} は definition.md の末尾に置いてください")
    section = execution.read_text(encoding="utf-8").strip()
    if not section:
        raise ValueError(f"空の実行章: {execution}")
    expected_heading = f"## {target_config['display_name']} での実行"
    if section.splitlines()[0] != expected_heading:
        raise ValueError(f"{execution}: 先頭行は '{expected_heading}' にしてください")
    for placeholder in FORBIDDEN_PLACEHOLDERS:
        if placeholder in section:
            raise ValueError(f"{execution}: 禁止されたプレースホルダ '{placeholder}' が含まれています")
    section = expand_agent_placeholders(section, target_policies, allowed_agents, str(execution))
    if kind != "claude-code":
        bad_script = BAD_RELATIVE_SCRIPT_RE.search(section)
        if bad_script:
            raise ValueError(f"{execution}: スクリプト参照はスキル相対の scripts/<ファイル名> に統一してください: {bad_script.group(0)}")
    use_cli = bool(target_config.get("cli_host_commands"))
    if use_cli:
        validate_cli_markdown(section, str(execution), CLI_FALLBACK_ALLOWED.get(name, ()), strict=strict)
    host_note = target_config.get("host_execution_note")
    if host_note and host_cmds:
        if use_cli:
            converted = []
            for cmd in host_cmds:
                if cmd not in CLI_COMMANDS:
                    raise ValueError(f"{name}/{target.name}: CLI_COMMANDS に未登録の host_commands です: {cmd}")
                converted.append(CLI_COMMANDS[cmd].format(target_id=target_config["id"]))
            formatted = "・".join(f"`{cmd}`" for cmd in converted)
        else:
            formatted = "・".join(f"`{cmd}`" for cmd in host_cmds)
        section = section + "\n\n" + host_note.replace("{commands}", formatted)
    return body.replace(SLOT, section)


def render_skill(source, target_config, target, kind, output, target_policies, *, strict=False):
    meta, body = definition(source / "definition.md")
    name = meta["name"]
    native = target / "skills" / name
    options_file = native / "settings.toml"
    options = read_toml(options_file) if options_file.exists() else {}
    common_keys = {"references", "requires", "shared_scripts", "host_commands"}
    native_keys = {"description", "target_scripts", "target_references", "agents", *common_keys}
    if kind == "claude-code":
        native_keys.update(("argument-hint", "allowed-tools"))
    if kind == "codex":
        native_keys.update(("short_description", "default_prompt"))
    for config, allowed, path in (
        (meta, {"name", "description", "invocation", *common_keys}, source / "definition.md"),
        (options, native_keys, options_file),
    ):
        unknown = config.keys() - allowed
        if unknown:
            raise ValueError(f"{path}: 未定義の項目 {sorted(unknown)}")
    for key in common_keys:
        overlap = set(meta.get(key, [])) & set(options.get(key, []))
        if overlap:
            raise ValueError(f"{options_file}: definition.md と重複する {key} が指定されています: {sorted(overlap)}")
    host_cmds = [
        *commands_list(meta.get("host_commands", []), f"{name}: host_commands"),
        *commands_list(options.get("host_commands", []), f"{options_file}: host_commands"),
    ]
    if host_cmds and body.splitlines().count(SLOT) == 0:
        raise ValueError(f"{name}/{target.name}: host_commands を使うスキルには {SLOT} が必要です")
    dest = output / "skills" / name
    dest.mkdir(parents=True)
    header, ui = make_header(meta, options, kind, strict=strict)
    if ui is not None:
        (dest / "agents").mkdir()
        (dest / "agents/openai.yaml").write_text(ui, encoding="utf-8")
    for resource in RESOURCE_DIRS:
        for owner in (source, native):
            copy_resources(owner / resource, dest / resource)
    shared = set(names(meta.get("references", []), "references"))
    shared.update(names(options.get("references", []), "references"))
    for entry in sorted(shared):
        copy_file(ROOT / "references" / entry, dest / "references" / entry)
    shared_scripts = set(names(meta.get("shared_scripts", []), "shared_scripts"))
    shared_scripts.update(names(options.get("shared_scripts", []), "shared_scripts"))
    for entry in sorted(shared_scripts):
        copy_file(ROOT / "scripts" / entry, dest / "scripts" / entry)
    for entry in names(options.get("target_scripts", []), "target_scripts"):
        copy_file(target / "scripts" / entry, dest / "scripts" / entry)
    for entry in names(options.get("target_references", []), "target_references"):
        ref_src = target / "references" / entry
        if target_config.get("cli_host_commands"):
            validate_cli_markdown(ref_src.read_text(encoding="utf-8"), str(ref_src), strict=strict)
        copy_file(ref_src, dest / "references" / entry)
    for cmd in host_cmds:
        script_rel = cmd.split()[0]
        scripts_root = (dest / "scripts").resolve()
        resolved = (dest / script_rel).resolve()
        if not resolved.is_relative_to(scripts_root) or not resolved.is_file():
            raise ValueError(f"{name}/{target.name}: host_commands の対象スクリプトが scripts/ 内にありません: {script_rel}")
    agent_files = names(options.get("agents", []), "agents")
    allowed_agents = {Path(agent).stem for agent in agent_files}
    body = render_execution(
        body,
        name,
        target_config,
        target,
        kind,
        native / "execution.md",
        host_cmds,
        target_policies=target_policies,
        allowed_agents=allowed_agents,
        strict=strict,
    )
    (dest / "SKILL.md").write_text(header + "\n" + body + "\n", encoding="utf-8")
    deps = set(names(meta.get("requires", []), "requires"))
    deps.update(names(options.get("requires", []), "requires"))
    return deps, agent_files


def validate_links(output, *, strict=False):
    for doc in sorted(output.rglob("*.md")):
        body = doc.read_text(encoding="utf-8")
        if doc.name == "SKILL.md":
            bad_ref = BACKTICK_REFERENCE_RE.search(body)
            if bad_ref:
                warn_or_raise(
                    f"{doc.relative_to(output)}: リファレンス参照は Markdown リンクに統一してください: {bad_ref.group(0)}",
                    strict,
                )
        links = re.findall(r"\[[^]\n]*\]\(([^)\s]+)\)", body)
        if doc.name == "SKILL.md":
            links.extend(re.findall(r"\$\{CLAUDE_SKILL_DIR\}/([a-zA-Z0-9_./-]+\.(?:md|sh|py))", body))
        for link in links:
            path = link.partition("#")[0]
            if path and "://" not in path:
                resolved = (doc.parent / path).resolve()
                if not resolved.is_relative_to(output) or not resolved.exists():
                    raise ValueError(f"{doc.relative_to(output)}: 配布物内で参照できません: {link}")


def validate_agent_placeholders(output):
    """配布物内の全ファイルに未展開または不正なエージェントプレースホルダが残っていないことを検査する。"""
    for path in regular_files(output):
        match = AGENT_PLACEHOLDER_LEFTOVER_BYTES_RE.search(path.read_bytes())
        if match:
            raise ValueError(
                f"{path.relative_to(output)}: 未展開または不正なエージェントプレースホルダが残っています: "
                f"{match.group(0).decode('ascii')}"
            )


def registry():
    result = {}
    aliases = {"all", "rules", "backup-replace", "allow-dirty", "takeover-runtime"}
    for config in sorted((ROOT / "targets").glob("*/target.toml")):
        target = read_toml(config)
        key, alias = target["id"], target["alias"]
        if key != config.parent.name or not NAME.fullmatch(key) or not NAME.fullmatch(alias) or alias in aliases:
            raise ValueError(f"{config}: 不正または重複した対象名です")
        display_name = target.get("display_name")
        if not isinstance(display_name, str) or not display_name.strip() or "\n" in display_name:
            raise ValueError(f"{config}: display_name を1行の文字列で指定してください")
        if "host_execution_note" in target:
            note = target["host_execution_note"]
            if not isinstance(note, str) or "{commands}" not in note or "\n" in note:
                raise ValueError(f"{config}: host_execution_note は {{commands}} を含む1行の文字列で指定してください")
        if "cli_host_commands" in target and not isinstance(target["cli_host_commands"], bool):
            raise ValueError(f"{config}: cli_host_commands は真偽値で指定してください")
        result[key] = target
        aliases.add(alias)
    if not result:
        raise ValueError("対象製品がありません")
    return result


def location_columns(target_id, group, locations, subdir_re=LOCATION_PATH_RE):
    """配置先グループの環境変数とパスを検証し、TSV 列を返す。"""
    env = locations.get("env", "-")
    if env != "-" and not ENV_VAR_RE.fullmatch(env):
        raise ValueError(f"{target_id}/{group}: 不正な環境変数")
    for key, pattern in (("default", LOCATION_PATH_RE), ("subdir", subdir_re)):
        if not pattern.fullmatch(locations[key]):
            raise ValueError(f"{target_id}/{group}: 不正な配置先")
    return [env, locations["default"], locations["subdir"]]


def registry_row(target):
    target_id = target["id"]
    columns = [target_id, target["alias"]]
    for group in ("skills", "agents"):
        columns.extend(location_columns(target_id, group, target[group]))
    rules = target.get("rules")
    if rules is None:
        columns.extend(["-", "-", "-", "-"])
    else:
        columns.extend(location_columns(target_id, "rules", rules, subdir_re=RULES_SUBDIR_RE))
        mode = rules.get("mode")
        if mode not in {"link", "marker"}:
            raise ValueError(f"{target_id}/rules: mode は link または marker です")
        columns.append(mode)
    return "\t".join(columns)


def render_rules(target, all_auto_skills, output, *, strict=False):
    source = ROOT / "rules/passive-skills.md"
    if not source.is_file() or source.is_symlink():
        raise ValueError(f"共通ルール原稿がありません: {source}")
    content = source.read_text(encoding="utf-8")
    mentioned = set(re.findall(r"`([a-z0-9]+(?:-[a-z0-9]+)*)`", content))
    unknown = mentioned - all_auto_skills
    if unknown:
        warn_or_raise(
            f"{source}: invocation=auto の実在スキルではない名前が含まれています: {sorted(unknown)}",
            strict,
        )
    missing = all_auto_skills - mentioned
    if missing:
        warn_or_raise(
            f"{source}: invocation=auto のスキルが不足しています: {sorted(missing)}",
            strict,
        )
    if "include_skills" in target:
        return
    copy_file(source, output / "rules/agent-skills.md")


def _check_python_file_imports(py_file: Path, allowed_local: set[str], label: str, *, strict: bool = False) -> None:
    stdlib = set(sys.stdlib_module_names)
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".", 1)[0]
                if top not in stdlib and top not in allowed_local:
                    warn_or_raise(f"{label}: ローカル import '{top}' が許可・同梱されていません", strict)
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                warn_or_raise(f"{label}: 配布・直接実行スクリプトで相対 import は使えません", strict)
            if node.module:
                top = node.module.split(".", 1)[0]
                if top not in stdlib and top not in allowed_local:
                    warn_or_raise(f"{label}: ローカル import '{top}' が許可・同梱されていません", strict)


def validate_local_python_imports(output, *, strict=False):
    """配布物内の Python スクリプトが import するローカル兄弟モジュールが同梱されているか再帰検査する。"""
    for skill_dir in sorted((output / "skills").glob("*")):
        scripts_dir = skill_dir / "scripts"
        if not scripts_dir.is_dir():
            continue
        for py_file in sorted(scripts_dir.rglob("*.py")):
            if not py_file.is_file():
                continue
            local_present = {p.stem for p in py_file.parent.glob("*.py") if p.is_file()}
            _check_python_file_imports(py_file, local_present, str(py_file.relative_to(output)), strict=strict)


def validate_root_runtime_imports(*, strict=False):
    """ランタイムや導入処理が直接実行するルート Python スクリプトの依存境界を検証する。"""
    _check_python_file_imports(ROOT / "scripts/safe_env.py", set(), "scripts/safe_env.py", strict=strict)
    _check_python_file_imports(
        ROOT / "scripts/agent-skills-dispatch.py", {"safe_env"}, "scripts/agent-skills-dispatch.py", strict=strict
    )


def render(target, output, target_policies, *, strict=False):
    all_source_dirs = {p.parent.name: p.parent for p in sorted((ROOT / "skills").glob("*/definition.md"))}
    if not all_source_dirs:
        raise ValueError("配布するスキルがありません")
    all_auto_skills = {
        name for name, src in all_source_dirs.items()
        if definition(src / "definition.md")[0]["invocation"] == "auto"
    }
    source_dirs = dict(all_source_dirs)
    native = ROOT / "targets" / target["id"]
    for overlay in (native / "skills").glob("*"):
        if overlay.is_dir() and overlay.name not in source_dirs:
            raise ValueError(f"共通原稿がありません: {overlay}")
    if "include_skills" in target:
        selected = names(target["include_skills"], "include_skills")
        source_dirs = {name: source_dirs[name] for name in sorted(selected)}
        if not source_dirs:
            raise ValueError(f"{native}: 配布対象を指定してください")
    for name, source in source_dirs.items():
        required, agents = render_skill(source, target, native, target["format"], output, target_policies, strict=strict)
        missing = required - source_dirs.keys()
        if missing or name in required:
            raise ValueError(f"{name}: 不正な依存先: {sorted(missing or {name})}")
        for agent in sorted(set(agents)):
            if not (native / "agents" / agent).is_file():
                raise ValueError(f"{name}: 必須のサブエージェントがありません: {agent}")
    render_agents(target, native, output, target_policies, strict=strict)
    if target.get("rules") is not None:
        render_rules(target, all_auto_skills, output, strict=strict)
    validate_links(output, strict=strict)
    validate_local_python_imports(output, strict=strict)
    files = [str(p.relative_to(output)) for p in regular_files(output)]
    (output / "files.txt").write_text("\n".join(files) + "\n", encoding="utf-8")
    validate_agent_placeholders(output)


def _assert_resource_parity(product_roots, skill_name, subdir, label, *, exclude_fn=None, show_diff=False, strict=False):
    """CLI 対象製品間で指定リソースディレクトリの構成と内容のバイト一致を検証する。"""
    present = {
        tid: root / "skills" / skill_name / subdir
        for tid, root in product_roots.items()
        if (root / "skills" / skill_name / subdir).is_dir()
    }
    if len(present) < 2:
        return
    file_maps = {}
    for tid, res_dir in present.items():
        excluded = exclude_fn(tid, skill_name) if exclude_fn else set()
        file_maps[tid] = {
            p.relative_to(res_dir): p
            for p in regular_files(res_dir)
            if p.name not in excluded
        }
    ordered_ids = sorted(file_maps)
    base_id = ordered_ids[0]
    base_files = file_maps[base_id]
    for other_id in ordered_ids[1:]:
        other_files = file_maps[other_id]
        if set(base_files) != set(other_files):
            suffix = (
                f": {sorted(str(p) for p in set(base_files) ^ set(other_files))}"
                if show_diff
                else ""
            )
            warn_or_raise(
                f"CLI 共通{label}の構成が {base_id} と {other_id} で一致しません ({skill_name}){suffix}",
                strict,
            )
            continue
        for rel, base_path in sorted(base_files.items()):
            if not filecmp.cmp(base_path, other_files[rel], shallow=False):
                warn_or_raise(
                    f"CLI 共通{label}の内容が {base_id} と {other_id} で一致しません: {skill_name}/{subdir}/{rel}",
                    strict,
                )


def validate_cli_shared_parity(stage, targets, chosen, write_mode, *, strict=False):
    """CLI_COMMANDS と dispatch.py SUBCOMMANDS の整合・実体存在・製品間バイト一致を検証する。"""
    subcommands = load_dispatch_subcommands()
    cli_subcommand_names = {cmd.split()[1] for cmd in CLI_COMMANDS.values()}
    dispatch_names = set(subcommands.keys())
    if cli_subcommand_names != dispatch_names:
        raise ValueError(
            "CLI_COMMANDS と agent-skills-dispatch.py の SUBCOMMANDS が一致しません: "
            f"{sorted(cli_subcommand_names ^ dispatch_names)}"
        )
    for script_rel, cli_cmd in CLI_COMMANDS.items():
        sub_name = cli_cmd.split()[1]
        _, _, dispatch_rel, _ = subcommands[sub_name]
        if Path(dispatch_rel).name != Path(script_rel).name:
            raise ValueError(
                f"CLI_COMMANDS[{script_rel}] と SUBCOMMANDS[{sub_name}] の対象スクリプト名が一致しません: {dispatch_rel}"
            )

    cli_ids = [tid for tid, cfg in targets.items() if cfg.get("cli_host_commands")]
    valid_scopes = {"any", "product", *targets.keys()}
    for name, (_, scope, _, _) in sorted(subcommands.items()):
        if scope not in valid_scopes:
            raise ValueError(f"SUBCOMMANDS[{name}] に未定義の scope が指定されています: {scope}")

    # include_skills 未設定の CLI 製品では SUBCOMMANDS の全実行先が stage 内に実在することを確認
    for tid in cli_ids:
        if tid not in chosen or "include_skills" in targets[tid]:
            continue
        prod_stage = stage / tid
        for name, (_, scope, rel_path, _) in sorted(subcommands.items()):
            if scope in ("any", "product") or scope == tid:
                target_file = prod_stage / rel_path
                if not target_file.is_file():
                    raise ValueError(f"{tid}: SUBCOMMANDS[{name}] の実行先が配布物にありません: {rel_path}")

    if len(cli_ids) < 2:
        return
    if write_mode and len(chosen) < len(targets):
        return
    product_roots = {}
    for tid in cli_ids:
        if tid in chosen:
            product_roots[tid] = stage / tid
        elif (DIST / tid).is_dir():
            product_roots[tid] = DIST / tid
    if len(product_roots) < 2:
        return

    def target_only_scripts(tid, skill_name):
        settings = ROOT / "targets" / tid / "skills" / skill_name / "settings.toml"
        excluded = set()
        if settings.is_file():
            opts = read_toml(settings)
            excluded.update(opts.get("target_scripts", []))
            excluded.update(opts.get("shared_scripts", []))
        return excluded

    shared_skills = sorted(
        {
            Path(rel_path).parts[1]
            for _, scope, rel_path, _ in subcommands.values()
            if scope in ("any", "product") and len(Path(rel_path).parts) >= 3 and Path(rel_path).parts[0] == "skills"
        }
    )
    if not shared_skills:
        raise ValueError("CLI 共通スクリプト一致検査の対象スキルが空です（SUBCOMMANDS の scope 定義を確認してください）")
    for skill_name in shared_skills:
        _assert_resource_parity(
            product_roots, skill_name, "scripts", "スクリプト", exclude_fn=target_only_scripts, show_diff=True, strict=strict
        )

    for skill_name in CLI_SHARED_ASSET_SKILLS:
        _assert_resource_parity(product_roots, skill_name, "assets", "アセット", strict=strict)


def inventory(directory, target):
    if target is None:
        return {p.relative_to(directory) for p in regular_files(directory)}
    paths = {p.relative_to(directory) for p in regular_files(directory / target)}
    for shared_file in ("targets.tsv", "cli-targets.txt"):
        meta_file = directory / shared_file
        if meta_file.is_symlink():
            raise ValueError(f"対象一覧には実ファイルを使ってください: {meta_file}")
        if meta_file.is_file():
            paths.add(Path(shared_file))
    return paths


def compare(source, dest, write, target):
    expected = inventory(source, target)
    actual = inventory(dest, target)
    updates = []
    for path in sorted(expected):
        generated, current = source / path, dest / path
        if path in actual:
            if (generated.stat().st_mode ^ current.stat().st_mode) & 0o111 == 0 and filecmp.cmp(generated, current, shallow=False):
                continue
        updates.append(path)
    obsolete = sorted(actual - expected)
    if write:
        existing_changes = set(obsolete) | (set(updates) & actual)
        if existing_changes:
            owned = set()
            previous = list(dest.glob("*/files.txt"))
            if previous:
                owned.add(Path("targets.tsv"))
                owned.add(Path("cli-targets.txt"))
            for listing in previous:
                prefix = listing.parent.relative_to(dest)
                owned.add(prefix / "files.txt")
                owned.update(prefix / path for path in listing.read_text(encoding="utf-8").splitlines())
            if (ROOT / ".git").exists():
                tracked = subprocess.check_output(["git", "-C", str(ROOT), "ls-files", "-z", "--", "dist"])
                owned.update(Path(os.fsdecode(p)).relative_to("dist") for p in tracked.split(b"\0") if p)
            unknown = existing_changes - owned
            if unknown:
                raise ValueError("配布外のファイルを保存しています。移動してから再生成してください: "
                                 + ", ".join(str(dest / p) for p in sorted(unknown)))
        for path in sorted(obsolete, key=lambda entry: entry.name == "files.txt"):
            (dest / path).unlink()
        selected = dest / target if target else dest
        for folder in sorted(selected.rglob("*"), reverse=True):
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
        for path in updates:
            current = dest / path
            current.parent.mkdir(parents=True, exist_ok=True)
            os.replace(source / path, current)
    return [(dest / path).relative_to(ROOT) for path in sorted(obsolete + updates)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="配布物を更新する")
    mode.add_argument("--check", action="store_true", help="編集せずに配布物を検査する")
    parser.add_argument("--target", help="一つの製品だけを対象にする")
    parser.add_argument("--strict", action="store_true", help="スタイル・記法・製品間差分などの警告もエラー扱いにする")
    args = parser.parse_args()
    sparse = subprocess.run(["git", "-C", str(ROOT), "config", "--bool", "core.sparseCheckout"], capture_output=True)
    if sparse.stdout.strip() == b"true":
        raise ValueError("生成と照合は全体を展開した checkout で実行してください")
    targets = registry()
    if args.target and args.target not in targets:
        parser.error("対象製品: " + ", ".join(targets))
    chosen = [args.target] if args.target else list(targets)
    policies = load_agent_policies(targets)
    if DIST.is_symlink():
        raise ValueError("dist には実ディレクトリを使ってください")
    staging_root = None
    if args.write:
        staging_root = ROOT / "artifacts"
        staging_root.mkdir(exist_ok=True)
        destination = DIST if DIST.exists() else ROOT
        if staging_root.is_symlink() or staging_root.stat().st_dev != destination.stat().st_dev:
            raise ValueError("原子的に置換するため、artifacts と dist は同じファイルシステム上の実ディレクトリに置いてください")
    with tempfile.TemporaryDirectory(prefix="skill-build-", dir=staging_root) as temp:
        stage = Path(temp).resolve()
        catalog = "\n".join(registry_row(t) for t in targets.values()) + "\n"
        (stage / "targets.tsv").write_text(catalog, encoding="utf-8")
        cli_ids = [t["id"] for t in targets.values() if t.get("cli_host_commands")]
        cli_products = load_python_constant(ROOT / "scripts/safe_env.py", "CLI_PRODUCTS", tuple)
        if set(cli_products) != set(cli_ids):
            raise ValueError(
                f"scripts/safe_env.py の CLI_PRODUCTS（{sorted(cli_products)}）が "
                f"cli_host_commands=true の製品一覧（{sorted(cli_ids)}）と一致しません"
            )
        (stage / "cli-targets.txt").write_text(
            ("\n".join(cli_ids) + "\n") if cli_ids else "",
            encoding="utf-8",
        )
        for key in chosen:
            render(targets[key], stage / key, policies[key], strict=args.strict)
        validate_root_runtime_imports(strict=args.strict)
        validate_cli_shared_parity(stage, targets, chosen, args.write, strict=args.strict)
        changes = compare(stage, DIST, args.write, args.target)
    for path in changes:
        print(path)
    print(f"対象 {', '.join(chosen)} / 差分 {len(changes)} 件")
    return int(args.check and bool(changes))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyError, OSError, ValueError) as error:
        sys.exit(f"配布物の検査に失敗しました: {error}")
