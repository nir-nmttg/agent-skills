#!/usr/bin/env python3
"""共通原稿と対象製品の定義から dist を生成・照合する（保守用）。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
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

from build_validators import (
    CLI_FALLBACK_ALLOWED,
    NAME,
    read_toml,
    regular_files,
    validate_agent_placeholders,
    validate_cli_manifest,
    validate_cli_markdown,
    validate_cli_shared_parity,
    validate_links,
    validate_local_python_imports,
    validate_root_runtime_imports,
    warn_or_raise,
)
import cli_manifest
from dist_catalog import (
    TARGET_ENV_RE as ENV_VAR_RE,
    TARGET_PATH_RE as LOCATION_PATH_RE,
)
from review_config import DEFAULT_REVIEWER, REVIEWERS
from review_providers import (
    EFFORTS,
    EFFORT_TIERS,
    INPUT_EFFORT_TIERS,
    REVIEWER_EFFORT_TABLE,
    REVIEWER_SPECS,
    resolve_root_family,
)
from safe_env import CLI_PRODUCTS, PRODUCTS

FORBIDDEN_AGENT_POLICY_KEYS = frozenset({"model", "effort", "model_reasoning_effort"})
FORBIDDEN_AGENT_MD_KEY_RE = re.compile(r'^["\']?(model|effort|model_reasoning_effort)["\']?\s*:')
AGENT_PLACEHOLDER_RE = re.compile(r"\{\{agent_(model|effort):([a-z0-9-]+)\}\}")
AGENT_PLACEHOLDER_LEFTOVER_RE = re.compile(r"\{\{agent[-_]")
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
    if kind in {"claude-code", "antigravity", "opencode"}:
        if meta["invocation"] == "manual":
            header.append("disable-model-invocation: true")
            if kind == "opencode":
                header.extend(["metadata:", '  "opencode/autoinvoke": false'])
        if kind in {"antigravity", "opencode"}:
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


def _validate_source_and_dest(source, dest, *, root=ROOT):
    if dest.exists():
        raise ValueError(f"{dest}: 資材の配布先が重複しています（{source}）")
    if source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to(root):
        raise ValueError(f"配布する実ファイルがありません: {source}")


def copy_file(source, dest, *, root=ROOT):
    _validate_source_and_dest(source, dest, root=root)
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


def _parse_fixed_policy(agent, fmt, entry, label):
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
    return {"agent": agent, "mode": "fixed", "model": model, "effort": effort}


def _parse_inherit_policy(agent, fmt, entry, label):
    if set(entry.keys()) != {"agent", "mode"}:
        raise ValueError(f"{label}: mode=inherit では agent と mode のみ指定できます")
    if fmt not in {"claude-code", "codex", "antigravity", "opencode"}:
        raise ValueError(f"{label}: エージェントポリシー未対応の配布形式です: {fmt}")
    return {"agent": agent, "mode": "inherit", "model": None, "effort": None}


def _parse_root_mapped_policy(target_id, agent, fmt, entry, effort_tiers_set, label):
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
        "agent": agent,
        "mode": "root_mapped",
        "reviewer": reviewer,
        "default_tier": default_tier,
        "model": resolved.model,
        "effort": resolved.effort,
    }


def load_agent_policies(targets, *, root=ROOT):
    """targets/agent-policies.toml を検証して読み込み、製品別・エージェント別辞書を返す。"""
    policy_path = root / "targets/agent-policies.toml"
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
        opencode_inherit_roles = {
            "delegate-codebase-exploration",
            "delegate-implementation",
            "delegate-automated-checks",
        }
        for target_id, entry in entries.items():
            label = f"{policy_path}: roles.{role}.{target_id}"
            if not isinstance(entry, dict):
                raise ValueError(f"{label}: テーブルが必要です")
            mode = entry.get("mode")
            if mode not in {"fixed", "inherit", "root_mapped"}:
                raise ValueError(f"{label}: mode は fixed / inherit / root_mapped のいずれかです: {mode!r}")

            agent = entry.get("agent")
            if not isinstance(agent, str) or not NAME.fullmatch(agent):
                raise ValueError(f"{label}: 不正な agent 名です: {agent!r}")
            if agent in by_target[target_id]:
                raise ValueError(f"{label}: 製品 '{target_id}' 内で agent '{agent}' が重複しています")

            fmt = targets[target_id]["format"]
            is_opencode_delegate_inherit = fmt == "opencode" and role in opencode_inherit_roles
            if is_opencode_delegate_inherit:
                if mode != "inherit":
                    raise ValueError(f"{label}: OpenCode の委任ロールは mode=inherit のみ指定できます: {mode!r}")
                if agent == "followup-reviewer":
                    raise ValueError(f"{label}: followup-reviewer は委任ロールに指定できません")
            elif (agent == "followup-reviewer") != (mode == "inherit"):
                raise ValueError(f"{label}: followup-reviewer と mode=inherit は1対1で一致させてください")
            if not is_opencode_delegate_inherit:
                role_modes.add(mode)

            if mode == "fixed":
                policy = _parse_fixed_policy(agent, fmt, entry, label)
            elif mode == "inherit":
                policy = _parse_inherit_policy(agent, fmt, entry, label)
            else:
                policy = _parse_root_mapped_policy(target_id, agent, fmt, entry, effort_tiers_set, label)
            by_target[target_id][agent] = policy

        if len(role_modes) > 1:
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
    mode_values = []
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
        elif key_name == "mode":
            mode_values.append(raw_rest.strip())

    if name_values != [stem]:
        raise ValueError(f"{source}: frontmatter に name: {stem} がちょうど 1 行必要です")
    if len(desc_indices) != 1:
        raise ValueError(f"{source}: frontmatter に description: 行がちょうど 1 行必要です")
    if kind == "antigravity" and (subagent_values != ["true"] or main_agent_values != ["false"]):
        raise ValueError(f"{source}: Antigravity サブエージェントには subagent: true と mainAgent: false がちょうど 1 行ずつ必要です")
    if kind == "opencode" and mode_values != ["subagent"]:
        raise ValueError(f"{source}: OpenCode サブエージェントには mode: subagent がちょうど 1 行必要です")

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
        inserted = [] if kind == "opencode" else ["model: inherit\n"]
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


def render_agents(target, native, output, target_policies, *, root=ROOT, strict=False):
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
        _validate_source_and_dest(source, dest, root=root)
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


def copy_resources(directory, destination, *, root=ROOT, exclude_names=()):
    excluded = set(exclude_names)
    for file in regular_files(directory):
        relative = file.relative_to(directory)
        if any(char in str(relative) for char in "\t\r\n"):
            raise ValueError(f"TSV の区切り文字は配布パスに使えません: {file}")
        if relative.name in excluded and len(relative.parts) == 1:
            continue
        if "__pycache__" not in relative.parts and not any(part.startswith(".") for part in relative.parts):
            copy_file(file, destination / relative, root=root)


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
        validate_cli_markdown(
            section,
            str(execution),
            CLI_FALLBACK_ALLOWED.get(name, ()),
            target_id=target_config["id"],
            strict=strict,
        )
    host_note = target_config.get("host_execution_note")
    if host_note and host_cmds:
        if use_cli:
            specs_by_ref = cli_manifest.script_command_map()
            target_id = target_config["id"]
            converted = []
            for cmd in host_cmds:
                spec = specs_by_ref.get(cmd)
                if spec is None:
                    raise ValueError(f"{name}/{target.name}: cli_manifest に未登録の host_commands です: {cmd}")
                if not cli_manifest.is_command_for_product(spec, target_id):
                    raise ValueError(
                        f"{name}/{target.name}: cli_manifest[{spec.name}] の scope（{spec.scope}）は "
                        f"{target_id} では利用できません: {cmd}"
                    )
                converted.append(f"agent-skills {spec.name}")
            formatted = "・".join(f"`{cmd}`" for cmd in converted)
        else:
            formatted = "・".join(f"`{cmd}`" for cmd in host_cmds)
        section = section + "\n\n" + host_note.replace("{commands}", formatted)
    return body.replace(SLOT, section)


def render_skill(source, target_config, target, kind, output, target_policies, *, root=ROOT, strict=False):
    meta, body = definition(source / "definition.md")
    name = meta["name"]
    native = target / "skills" / name
    options_file = native / "settings.toml"
    options = read_toml(options_file) if options_file.exists() else {}
    common_keys = {"references", "requires", "shared_scripts", "host_commands"}
    native_keys = {"target_scripts", "target_references", "agents", *common_keys}
    if meta["invocation"] == "manual":
        native_keys.add("description")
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
    is_cli_target = bool(target_config.get("cli_host_commands"))
    keep_host_scripts = (not is_cli_target) or (name in CLI_FALLBACK_ALLOWED)
    # CLI 製品ではルート scripts/ に正本があるホストスクリプトのみ dist 複製を省き、
    # skills/*/scripts/ 固有スクリプト（github-todo.sh 等）は sparse checkout 互換のため dist に残す
    root_host_script_names = {
        Path(cmd.split()[0]).name
        for cmd in host_cmds
        if (root / "scripts" / Path(cmd.split()[0]).name).is_file()
        and not (root / "scripts" / Path(cmd.split()[0]).name).is_symlink()
    }
    for resource in RESOURCE_DIRS:
        for owner in (source, native):
            if resource == "scripts" and not keep_host_scripts:
                copy_resources(
                    owner / resource,
                    dest / resource,
                    root=root,
                    exclude_names=root_host_script_names,
                )
                continue
            copy_resources(owner / resource, dest / resource, root=root)
    shared = set(names(meta.get("references", []), "references"))
    shared.update(names(options.get("references", []), "references"))
    for entry in sorted(shared):
        copy_file(root / "references" / entry, dest / "references" / entry, root=root)
    shared_scripts = set(names(meta.get("shared_scripts", []), "shared_scripts"))
    shared_scripts.update(names(options.get("shared_scripts", []), "shared_scripts"))
    if keep_host_scripts:
        for entry in sorted(shared_scripts):
            copy_file(root / "scripts" / entry, dest / "scripts" / entry, root=root)
        for entry in names(options.get("target_scripts", []), "target_scripts"):
            copy_file(target / "scripts" / entry, dest / "scripts" / entry, root=root)
    else:
        for entry in sorted(shared_scripts):
            cand = root / "scripts" / entry
            if not cand.is_file() or cand.is_symlink():
                raise ValueError(f"{name}/{target.name}: shared_scripts のファイルが見つかりません: scripts/{entry}")
            # スキル固有ホストスクリプト（dist へ残すもの）が参照する非ホスト補助スクリプトは dist にも残す
            if entry == "repo-root.sh" and (dest / "scripts").is_dir():
                copy_file(cand, dest / "scripts" / entry, root=root)
        for entry in names(options.get("target_scripts", []), "target_scripts"):
            cand = target / "scripts" / entry
            if not cand.is_file() or cand.is_symlink():
                raise ValueError(f"{name}/{target.name}: target_scripts のファイルが見つかりません: {entry}")
    for entry in names(options.get("target_references", []), "target_references"):
        ref_src = target / "references" / entry
        if is_cli_target:
            validate_cli_markdown(
                ref_src.read_text(encoding="utf-8"),
                str(ref_src),
                target_id=target_config["id"],
                strict=strict,
            )
        copy_file(ref_src, dest / "references" / entry, root=root)
    for cmd in host_cmds:
        script_rel = cmd.split()[0]
        rel_parts = Path(script_rel).parts
        if (
            len(rel_parts) != 2
            or rel_parts[0] != "scripts"
            or rel_parts[1] in ("", ".", "..")
            or script_rel != f"scripts/{rel_parts[1]}"
        ):
            raise ValueError(f"{name}/{target.name}: host_commands の対象スクリプトが scripts/ 内にありません: {script_rel}")
        if keep_host_scripts:
            scripts_root = (dest / "scripts").resolve()
            resolved = (dest / script_rel).resolve()
            if not resolved.is_relative_to(scripts_root) or not resolved.is_file():
                raise ValueError(f"{name}/{target.name}: host_commands の対象スクリプトが scripts/ 内にありません: {script_rel}")
        else:
            fname = rel_parts[1]
            candidates_host = (
                root / "scripts" / fname,
                dest / "scripts" / fname,
            )
            if not any(c.is_file() and not c.is_symlink() for c in candidates_host):
                raise ValueError(f"{name}/{target.name}: host_commands の対象スクリプトが正本に見つかりません: {script_rel}")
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


def registry(*, root=ROOT):
    result = {}
    aliases = {"all", "installed", "unlink", "switch", "rules", "backup-replace", "allow-dirty", "takeover-runtime"}
    for config in sorted((root / "targets").glob("*/target.toml")):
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


def location_columns(target_id, group, locations):
    """配置先グループの環境変数とパスを検証し、TSV 列を返す。"""
    env = locations.get("env", "-")
    if env != "-" and not ENV_VAR_RE.fullmatch(env):
        raise ValueError(f"{target_id}/{group}: 不正な環境変数")
    for key in ("default", "subdir"):
        if not LOCATION_PATH_RE.fullmatch(locations[key]):
            raise ValueError(f"{target_id}/{group}: 不正な配置先")
    return [env, locations["default"], locations["subdir"]]


def registry_row(target):
    target_id = target["id"]
    columns = [target_id, target["alias"]]
    for group in ("skills", "agents"):
        columns.extend(location_columns(target_id, group, target[group]))
    return "\t".join(columns)


def render(target, output, target_policies, *, root=ROOT, strict=False):
    source_dirs = {p.parent.name: p.parent for p in sorted((root / "skills").glob("*/definition.md"))}
    if not source_dirs:
        raise ValueError("配布するスキルがありません")
    native = root / "targets" / target["id"]
    for overlay in (native / "skills").glob("*"):
        if overlay.is_dir() and overlay.name not in source_dirs:
            raise ValueError(f"共通原稿がありません: {overlay}")
    if "include_skills" in target:
        selected = names(target["include_skills"], "include_skills")
        source_dirs = {name: source_dirs[name] for name in sorted(selected)}
        if not source_dirs:
            raise ValueError(f"{native}: 配布対象を指定してください")
    for name, source in source_dirs.items():
        required, agents = render_skill(
            source, target, native, target["format"], output, target_policies, root=root, strict=strict
        )
        missing = required - source_dirs.keys()
        if missing or name in required:
            raise ValueError(f"{name}: 不正な依存先: {sorted(missing or {name})}")
        for agent in sorted(set(agents)):
            if not (native / "agents" / agent).is_file():
                raise ValueError(f"{name}: 必須のサブエージェントがありません: {agent}")
    render_agents(target, native, output, target_policies, root=root, strict=strict)
    validate_links(output, strict=strict)
    validate_local_python_imports(output, strict=strict)
    files = [str(p.relative_to(output)) for p in regular_files(output)]
    (output / "files.txt").write_text("\n".join(files) + "\n", encoding="utf-8")
    validate_agent_placeholders(output)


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


def compare(source, dest, write, target, *, root=ROOT):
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
            if (root / ".git").exists():
                tracked = subprocess.check_output(["git", "-C", str(root), "ls-files", "-z", "--", "dist"])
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
    return [(dest / path).relative_to(root) for path in sorted(obsolete + updates)]


def main(argv: list[str] | None = None, *, root: Path | None = None) -> int:
    active_root = ROOT if root is None else Path(root).resolve()
    active_dist = active_root / "dist"
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="配布物を更新する")
    mode.add_argument("--check", action="store_true", help="編集せずに配布物を検査する")
    parser.add_argument("--target", help="一つの製品だけを対象にする")
    parser.add_argument("--strict", action="store_true", help="スタイル・記法・製品間差分などの警告もエラー扱いにする")
    args = parser.parse_args(argv)
    if (active_root / ".git").exists():
        sparse = subprocess.run(
            ["git", "-C", str(active_root), "config", "--bool", "core.sparseCheckout"],
            capture_output=True,
        )
        if sparse.stdout.strip() == b"true":
            raise ValueError("生成と照合は全体を展開した checkout で実行してください")
    targets = registry(root=active_root)
    if args.target and args.target not in targets:
        parser.error("対象製品: " + ", ".join(targets))
    chosen = [args.target] if args.target else list(targets)
    policies = load_agent_policies(targets, root=active_root)
    if active_dist.is_symlink():
        raise ValueError("dist には実ディレクトリを使ってください")
    staging_root = None
    if args.write:
        staging_root = active_root / "artifacts"
        staging_root.mkdir(exist_ok=True)
        destination = active_dist if active_dist.exists() else active_root
        if staging_root.is_symlink() or staging_root.stat().st_dev != destination.stat().st_dev:
            raise ValueError("原子的に置換するため、artifacts と dist は同じファイルシステム上の実ディレクトリに置いてください")
    with tempfile.TemporaryDirectory(prefix="skill-build-", dir=staging_root) as temp:
        stage = Path(temp).resolve()
        catalog = "\n".join(registry_row(t) for t in targets.values()) + "\n"
        (stage / "targets.tsv").write_text(catalog, encoding="utf-8")
        cli_ids = [t["id"] for t in targets.values() if t.get("cli_host_commands")]
        if args.target is None and set(PRODUCTS) != set(targets):
            raise ValueError(
                f"scripts/safe_env.py の PRODUCTS（{sorted(PRODUCTS)}）が "
                f"targets/*/target.toml の製品一覧（{sorted(targets)}）と一致しません"
            )
        if set(CLI_PRODUCTS) != set(cli_ids):
            raise ValueError(
                f"scripts/safe_env.py の CLI_PRODUCTS（{sorted(CLI_PRODUCTS)}）が "
                f"cli_host_commands=true の製品一覧（{sorted(cli_ids)}）と一致しません"
            )
        if args.target is None and set(DEFAULT_REVIEWER) != set(targets):
            raise ValueError(
                f"scripts/review_config.py の DEFAULT_REVIEWER（{sorted(DEFAULT_REVIEWER)}）が "
                f"targets/*/target.toml の製品一覧（{sorted(targets)}）と一致しません"
            )
        for prod_id in chosen:
            if prod_id in PRODUCTS and prod_id not in DEFAULT_REVIEWER:
                raise ValueError(
                    f"scripts/review_config.py の DEFAULT_REVIEWER に {prod_id} が定義されていません"
                )
            if prod_id not in DEFAULT_REVIEWER:
                continue
            expected_default = DEFAULT_REVIEWER[prod_id]
            if expected_default == "root":
                if prod_id == "antigravity":
                    raise ValueError(f"scripts/review_config.py の既定担当 {prod_id}='root' は許可されていません")
                followup_policy = policies[prod_id].get("followup-reviewer")
                if not followup_policy or followup_policy.get("mode") != "inherit":
                    raise ValueError(
                        f"{prod_id} の既定担当が 'root' ですが agent-policies.toml に mode=inherit の followup-reviewer がありません"
                    )
                for agent_name, agent_policy in policies[prod_id].items():
                    if agent_policy.get("mode") == "root_mapped":
                        raise ValueError(
                            f"{prod_id} のネイティブレビュー担当 {agent_name}（reviewer={agent_policy.get('reviewer')}）が "
                            f"scripts/review_config.py の既定担当（'root'）と一致しません"
                        )
                continue
            if expected_default not in REVIEWERS or expected_default not in REVIEWER_SPECS:
                raise ValueError(
                    f"scripts/review_config.py の既定担当 {prod_id}={expected_default!r} が未定義です"
                )
            has_root_mapped = False
            for agent_name, agent_policy in policies[prod_id].items():
                if agent_policy.get("mode") == "root_mapped" and agent_policy.get("reviewer") in REVIEWERS:
                    has_root_mapped = True
                    if expected_default != agent_policy["reviewer"]:
                        raise ValueError(
                            f"{prod_id} のネイティブレビュー担当 {agent_name}（reviewer={agent_policy['reviewer']}）が "
                            f"scripts/review_config.py の既定担当（{expected_default}）と一致しません"
                        )
            if not has_root_mapped and prod_id == "antigravity":
                if REVIEWER_SPECS[expected_default].external_provider != "agy":
                    raise ValueError(
                        f"antigravity の既定担当（{expected_default}）は agy プロバイダにしてください"
                    )
        root_script_names = {p.name for p in (active_root / "scripts").iterdir() if p.is_file()}
        skills_root = active_root / "skills"
        if skills_root.is_dir():
            for skill_scripts_dir in sorted(skills_root.glob("*/scripts")):
                if not skill_scripts_dir.is_dir():
                    continue
                for script_file in sorted(skill_scripts_dir.iterdir()):
                    if script_file.is_file() and script_file.name in root_script_names:
                        raise ValueError(
                            f"スキル固有スクリプト {script_file.relative_to(active_root)} が "
                            f"ルート scripts/{script_file.name} と同名衝突しています"
                        )
        validate_cli_manifest(targets)
        (stage / "cli-targets.txt").write_text(
            ("\n".join(cli_ids) + "\n") if cli_ids else "",
            encoding="utf-8",
        )
        with ThreadPoolExecutor(max_workers=len(chosen)) as pool:
            futures = [
                pool.submit(
                    render, targets[key], stage / key, policies[key], root=active_root, strict=args.strict
                )
                for key in chosen
            ]
            for future in futures:
                future.result()
        validate_root_runtime_imports(active_root, strict=args.strict)
        validate_cli_shared_parity(stage, targets, chosen, args.write, active_root, active_dist, strict=args.strict)
        changes = compare(stage, active_dist, args.write, args.target, root=active_root)
    for path in changes:
        print(path)
    print(f"対象 {', '.join(chosen)} / 差分 {len(changes)} 件")
    return int(args.check and bool(changes))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyError, OSError, ValueError) as error:
        sys.exit(f"配布物の検査に失敗しました: {error}")
