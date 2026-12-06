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
DIST = ROOT / "dist"
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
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
    "scripts/workflow.py": "agent-skills workflow",
    "scripts/review.py": "agent-skills review",
    "scripts/omni_review.py": "agent-skills configure-reviews",
    "scripts/worktree.py": "agent-skills worktree",
    "scripts/changes.py": "agent-skills changes",
    "scripts/check_skills.py": "agent-skills check-skills",
    "scripts/update.sh": "agent-skills update-skills",
    "scripts/github-todo.sh": "agent-skills list-github-todos",
    "scripts/git-pr-state.sh": "agent-skills git-pr-state",
    "scripts/run_hydrogen.py": "agent-skills hydrogen",
    "scripts/new-rename-files-run.sh": "agent-skills rename-run",
}
CLI_FALLBACK_ALLOWED = {
    "check-skills": {"scripts/check_skills.py"},
    "update-skills": {"scripts/update.sh"},
}
CLI_SHARED_ASSET_SKILLS = ("review-plan", "review-changes", "review-architecture")
CLI_FORBIDDEN_SYNTAX_RE = re.compile(
    r"&&|\|\||;|\||[<>]|`|\$\(|\$\{|\$[A-Za-z_@*#?0-9]|\{[^}\s]*,[^}\s]*\}|&\s*$"
)


def load_dispatch_subcommands():
    """scripts/agent-skills-dispatch.py の SUBCOMMANDS 定義を AST から安全に読み取る。"""
    dispatch_file = ROOT / "scripts/agent-skills-dispatch.py"
    if not dispatch_file.is_file():
        raise ValueError(f"ディスパッチャが見つかりません: {dispatch_file}")
    tree = ast.parse(dispatch_file.read_text(encoding="utf-8"), filename=str(dispatch_file))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "SUBCOMMANDS":
                    value = ast.literal_eval(node.value)
                    if isinstance(value, dict):
                        return value
    raise ValueError(f"{dispatch_file}: SUBCOMMANDS 定義が見つかりません")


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


def make_header(meta, options, kind):
    name = meta["name"]
    desc = options.get("description", meta["description"])
    limit = 120 if meta["invocation"] == "manual" else 200
    if not isinstance(desc, str) or not desc.strip() or len(desc) > limit or "\n" in desc:
        raise ValueError(f"{name}: description を1行・{limit}文字以内で指定してください")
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


def copy_file(source, dest):
    if dest.exists():
        raise ValueError(f"{dest}: 資材の配布先が重複しています（{source}）")
    if source.is_symlink() or not source.is_file() or not source.resolve().is_relative_to(ROOT):
        raise ValueError(f"配布する実ファイルがありません: {source}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest)
    dest.chmod(0o755 if source.stat().st_mode & 0o111 else 0o644)


def copy_resources(directory, destination):
    for file in regular_files(directory):
        relative = file.relative_to(directory)
        if any(char in str(relative) for char in "\t\r\n"):
            raise ValueError(f"TSV の区切り文字は配布パスに使えません: {file}")
        if "__pycache__" not in relative.parts and not any(part.startswith(".") for part in relative.parts):
            copy_file(file, destination / relative)


def validate_cli_markdown(text, label, allowed_direct_scripts=()):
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
                _check_cli_command_line(pending, label)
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
            _check_cli_command_line(logical, label)
    if pending:
        _check_cli_command_line(pending, label)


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


def _check_cli_command_line(line, label):
    if line.startswith("#"):
        return
    if not re.search(r"(?<![A-Za-z0-9_.-])agent-skills(?![A-Za-z0-9_.-])", line):
        return
    first_token = line.split(None, 1)[0]
    if first_token != "agent-skills":
        raise ValueError(
            f"{label}: agent-skills 呼び出し行は先頭を 'agent-skills' にしてください（ラッパーや変数代入不可）: {line}"
        )
    cleaned = re.sub(r"<[^>\s]+>", "PLACEHOLDER", line)
    cleaned = _strip_optional_bracket_pipes(cleaned)
    bad = CLI_FORBIDDEN_SYNTAX_RE.search(cleaned)
    if bad:
        raise ValueError(
            f"{label}: プレフィックス承認を阻害する構文 '{bad.group(0)}' が agent-skills 呼び出し行に含まれています: {line}"
        )


def render_execution(body, name, target_config, target, kind, execution, host_cmds):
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
    if kind != "claude-code":
        bad_script = BAD_RELATIVE_SCRIPT_RE.search(section)
        if bad_script:
            raise ValueError(f"{execution}: スクリプト参照はスキル相対の scripts/<ファイル名> に統一してください: {bad_script.group(0)}")
    use_cli = bool(target_config.get("cli_host_commands"))
    if use_cli:
        validate_cli_markdown(section, str(execution), CLI_FALLBACK_ALLOWED.get(name, ()))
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


def render_skill(source, target_config, target, kind, output):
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
    header, ui = make_header(meta, options, kind)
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
            validate_cli_markdown(ref_src.read_text(encoding="utf-8"), str(ref_src))
        copy_file(ref_src, dest / "references" / entry)
    for cmd in host_cmds:
        script_rel = cmd.split()[0]
        scripts_root = (dest / "scripts").resolve()
        resolved = (dest / script_rel).resolve()
        if not resolved.is_relative_to(scripts_root) or not resolved.is_file():
            raise ValueError(f"{name}/{target.name}: host_commands の対象スクリプトが scripts/ 内にありません: {script_rel}")
    body = render_execution(body, name, target_config, target, kind, native / "execution.md", host_cmds)
    (dest / "SKILL.md").write_text(header + "\n" + body + "\n", encoding="utf-8")
    deps = set(names(meta.get("requires", []), "requires"))
    deps.update(names(options.get("requires", []), "requires"))
    return deps, names(options.get("agents", []), "agents")


def validate_links(output):
    for doc in output.rglob("*.md"):
        body = doc.read_text(encoding="utf-8")
        if doc.name == "SKILL.md":
            bad_ref = BACKTICK_REFERENCE_RE.search(body)
            if bad_ref:
                raise ValueError(f"{doc.relative_to(output)}: リファレンス参照は Markdown リンクに統一してください: {bad_ref.group(0)}")
        links = re.findall(r"\[[^]\n]*\]\(([^)\s]+)\)", body)
        if doc.name == "SKILL.md":
            links.extend(re.findall(r"\$\{CLAUDE_SKILL_DIR\}/([a-zA-Z0-9_./-]+\.(?:md|sh|py))", body))
        for link in links:
            path = link.partition("#")[0]
            if path and "://" not in path:
                resolved = (doc.parent / path).resolve()
                if not resolved.is_relative_to(output) or not resolved.exists():
                    raise ValueError(f"{doc.relative_to(output)}: 配布物内で参照できません: {link}")


def registry():
    result = {}
    aliases = {"all", "rules", "allow-dirty", "takeover-runtime"}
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


def render_rules(target, all_auto_skills, output):
    source = ROOT / "rules/passive-skills.md"
    if not source.is_file() or source.is_symlink():
        raise ValueError(f"共通ルール原稿がありません: {source}")
    content = source.read_text(encoding="utf-8")
    mentioned = set(re.findall(r"`([a-z0-9]+(?:-[a-z0-9]+)*)`", content))
    unknown = mentioned - all_auto_skills
    if unknown:
        raise ValueError(f"{source}: invocation=auto の実在スキルではない名前が含まれています: {sorted(unknown)}")
    missing = all_auto_skills - mentioned
    if missing:
        raise ValueError(f"{source}: invocation=auto のスキルが不足しています: {sorted(missing)}")
    if "include_skills" in target:
        return
    copy_file(source, output / "rules/agent-skills.md")


def _check_python_file_imports(py_file: Path, allowed_local: set[str], label: str) -> None:
    stdlib = set(sys.stdlib_module_names)
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".", 1)[0]
                if top not in stdlib and top not in allowed_local:
                    raise ValueError(f"{label}: ローカル import '{top}' が許可・同梱されていません")
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                raise ValueError(f"{label}: 配布・直接実行スクリプトで相対 import は使えません")
            if node.module:
                top = node.module.split(".", 1)[0]
                if top not in stdlib and top not in allowed_local:
                    raise ValueError(f"{label}: ローカル import '{top}' が許可・同梱されていません")


def validate_local_python_imports(output):
    """配布物内の Python スクリプトが import するローカル兄弟モジュールが同梱されているか再帰検査する。"""
    for skill_dir in sorted((output / "skills").glob("*")):
        scripts_dir = skill_dir / "scripts"
        if not scripts_dir.is_dir():
            continue
        for py_file in sorted(scripts_dir.rglob("*.py")):
            if not py_file.is_file():
                continue
            local_present = {p.stem for p in py_file.parent.glob("*.py") if p.is_file()}
            _check_python_file_imports(py_file, local_present, str(py_file.relative_to(output)))


def validate_root_runtime_imports():
    """ランタイムや導入処理が直接実行するルート Python スクリプトの依存境界を検証する。"""
    _check_python_file_imports(ROOT / "scripts/safe_env.py", set(), "scripts/safe_env.py")
    _check_python_file_imports(ROOT / "scripts/agent-skills-dispatch.py", {"safe_env"}, "scripts/agent-skills-dispatch.py")
    _check_python_file_imports(ROOT / "scripts/runtime-install.py", {"safe_env"}, "scripts/runtime-install.py")


def render(target, output):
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
        required, agents = render_skill(source, target, native, target["format"], output)
        missing = required - source_dirs.keys()
        if missing or name in required:
            raise ValueError(f"{name}: 不正な依存先: {sorted(missing or {name})}")
        for agent in sorted(set(agents)):
            if not (native / "agents" / agent).is_file():
                raise ValueError(f"{name}: 必須のサブエージェントがありません: {agent}")
    copy_resources(native / "agents", output / "agents")
    if target.get("rules") is not None:
        render_rules(target, all_auto_skills, output)
    validate_links(output)
    validate_local_python_imports(output)
    files = [str(p.relative_to(output)) for p in regular_files(output)]
    (output / "files.txt").write_text("\n".join(files) + "\n", encoding="utf-8")


def _assert_resource_parity(product_roots, skill_name, subdir, label, *, exclude_fn=None, show_diff=False):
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
            raise ValueError(
                f"CLI 共通{label}の構成が {base_id} と {other_id} で一致しません ({skill_name}){suffix}"
            )
        for rel, base_path in sorted(base_files.items()):
            if not filecmp.cmp(base_path, other_files[rel], shallow=False):
                raise ValueError(
                    f"CLI 共通{label}の内容が {base_id} と {other_id} で一致しません: {skill_name}/{subdir}/{rel}"
                )


def validate_cli_shared_parity(stage, targets, chosen, write_mode):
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
            product_roots, skill_name, "scripts", "スクリプト", exclude_fn=target_only_scripts, show_diff=True
        )

    for skill_name in CLI_SHARED_ASSET_SKILLS:
        _assert_resource_parity(product_roots, skill_name, "assets", " assets ")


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
    args = parser.parse_args()
    sparse = subprocess.run(["git", "-C", str(ROOT), "config", "--bool", "core.sparseCheckout"], capture_output=True)
    if sparse.stdout.strip() == b"true":
        raise ValueError("生成と照合は全体を展開した checkout で実行してください")
    targets = registry()
    if args.target and args.target not in targets:
        parser.error("対象製品: " + ", ".join(targets))
    chosen = [args.target] if args.target else list(targets)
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
        (stage / "cli-targets.txt").write_text(
            ("\n".join(cli_ids) + "\n") if cli_ids else "",
            encoding="utf-8",
        )
        for key in chosen:
            render(targets[key], stage / key)
        validate_root_runtime_imports()
        validate_cli_shared_parity(stage, targets, chosen, args.write)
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
