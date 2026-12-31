"""配布物・定義・CLI 整合性を検証する開発時専用モジュール（dist/ 非同梱・Python 3.11+）。"""
import ast
import filecmp
import functools
from pathlib import Path
import re
import sys

try:
    import tomllib
except ImportError:
    sys.exit("配布物の生成・照合には Python 3.11 以降を使ってください。")

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import cli_manifest

NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
AGENT_PLACEHOLDER_LEFTOVER_BYTES_RE = re.compile(rb"\{\{agent[-_]")
BACKTICK_REFERENCE_RE = re.compile(r"`(?:(?:\.\./)+[a-z0-9-]+/)?references/[a-zA-Z0-9_.-]+\.md`")
CLI_FALLBACK_ALLOWED = {
    "check-skills": {"scripts/check_skills.py"},
    "update-skills": {"scripts/update.sh"},
}
CLI_SHARED_ASSET_SKILLS = (
    "configure-reviews",
    "review-code-changes",
    "magi-planning",
)
CLI_FORBIDDEN_SYNTAX_RE = re.compile(
    r"&&|\|\||;|\||[<>]|`|\$\(|\$\{|\$[A-Za-z_@*#?0-9]|\{[^}\s]*,[^}\s]*\}|&\s*$"
)


def warn_or_raise(message, strict):
    if strict:
        raise ValueError(message)
    print(f"警告: {message}", file=sys.stderr)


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


def read_toml(path):
    with path.open("rb") as source:
        return tomllib.load(source)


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


def _check_cli_command_line(line, label, *, target_id=None, strict=False, commands=None):
    if line.startswith("#"):
        return
    if not re.search(r"(?<![A-Za-z0-9_.-])agent-skills(?![A-Za-z0-9_.-])", line):
        return
    tokens = line.split()
    first_token = tokens[0]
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
    if target_id and len(tokens) >= 2:
        sub = tokens[1]
        active_commands = cli_manifest.command_map() if commands is None else commands
        spec = active_commands.get(sub)
        if spec is None:
            if sub not in ("help", "version", "-h", "--help"):
                warn_or_raise(f"{label}: 未定義の CLI サブコマンド '{sub}' が含まれています: {line}", strict)
            return
        if not cli_manifest.is_command_for_product(spec, target_id):
            warn_or_raise(
                f"{label}: {target_id} では利用できないサブコマンド '{sub}' が含まれています: {line}",
                strict,
            )
            return
        rest = tokens[2:]
        has_expected_product = (
            (len(rest) >= 2 and rest[0] == "--product" and rest[1] == target_id)
            or (len(rest) >= 1 and rest[0] == f"--product={target_id}")
        )
        if cli_manifest.requires_product_flag(spec):
            if not has_expected_product:
                warn_or_raise(
                    f"{label}: 製品依存サブコマンド '{sub}' には直後に '--product {target_id}' を明示してください: {line}",
                    strict,
                )
        elif rest and (rest[0] == "--product" or rest[0].startswith("--product=")):
            if not has_expected_product:
                warn_or_raise(
                    f"{label}: '--product' の対象製品が {target_id} と一致しません: {line}",
                    strict,
                )


def validate_cli_markdown(text, label, allowed_direct_scripts=(), *, target_id=None, strict=False):
    """cli_host_commands 対象文書で旧ホスト直接参照・プレフィックス承認阻害構文・製品明示を検査する。"""
    allowed = set(allowed_direct_scripts)
    commands = cli_manifest.command_map()
    for script_rel in cli_manifest.cli_commands_map():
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
            if target_id:
                for inline in re.findall(r"`([^`\n]+)`", stripped):
                    inline_s = inline.strip()
                    if not inline_s.startswith("agent-skills "):
                        continue
                    itokens = inline_s.split()
                    if len(itokens) >= 2:
                        spec = commands.get(itokens[1])
                        if spec is not None and cli_manifest.requires_product_flag(spec) and (
                            len(itokens) >= 3 or spec.scope == "product"
                        ):
                            _check_cli_command_line(
                                inline_s, label, target_id=target_id, strict=strict, commands=commands
                            )
            continue
        if stripped.startswith(fence_marker) and set(stripped) == {fence_marker[0]}:
            if pending:
                _check_cli_command_line(pending, label, target_id=target_id, strict=strict, commands=commands)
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
            _check_cli_command_line(logical, label, target_id=target_id, strict=strict, commands=commands)
    if pending:
        _check_cli_command_line(pending, label, target_id=target_id, strict=strict, commands=commands)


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


_STDLIB_MODULES = frozenset(sys.stdlib_module_names)


@functools.lru_cache(maxsize=512)
def _extract_python_import_events(source: str) -> tuple[tuple[str, str], ...]:
    tree = ast.parse(source)
    events: list[tuple[str, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                events.append(("import", alias.name.split(".", 1)[0]))
        elif isinstance(node, ast.ImportFrom):
            if node.level > 0:
                events.append(("relative", ""))
            if node.module:
                events.append(("import", node.module.split(".", 1)[0]))
    return tuple(events)


def _check_python_file_imports(py_file: Path, allowed_local: set[str], label: str, *, strict: bool = False) -> None:
    source = py_file.read_text(encoding="utf-8")
    try:
        events = _extract_python_import_events(source)
    except SyntaxError:
        ast.parse(source, filename=str(py_file))
        raise
    for kind, top in events:
        if kind == "relative":
            warn_or_raise(f"{label}: 配布・直接実行スクリプトで相対 import は使えません", strict)
        elif top not in _STDLIB_MODULES and top not in allowed_local:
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


def validate_root_runtime_imports(root: Path, *, strict=False):
    """ランタイムや導入処理が直接実行するルート Python スクリプトの依存境界を検証する。"""
    _check_python_file_imports(root / "scripts/safe_env.py", set(), "scripts/safe_env.py", strict=strict)
    _check_python_file_imports(root / "scripts/cli_manifest.py", set(), "scripts/cli_manifest.py", strict=strict)
    _check_python_file_imports(root / "scripts/dist_catalog.py", set(), "scripts/dist_catalog.py", strict=strict)
    _check_python_file_imports(
        root / "scripts/agent-skills-dispatch.py",
        {"safe_env", "cli_manifest", "dist_catalog"},
        "scripts/agent-skills-dispatch.py",
        strict=strict,
    )
    root_scripts_dir = root / "scripts"
    dev_only_modules = {"build-skills", "build_validators", "run-tests"}
    root_py_present = {
        p.stem
        for p in root_scripts_dir.glob("*.py")
        if p.is_file() and not p.is_symlink() and p.stem not in dev_only_modules
    }
    strict_boundary_modules = {"safe_env", "cli_manifest", "dist_catalog", "agent-skills-dispatch"}
    runtime_modules = root_py_present - strict_boundary_modules
    for cand in sorted(root_scripts_dir.glob("*.py")):
        if cand.is_file() and not cand.is_symlink() and cand.stem in runtime_modules:
            _check_python_file_imports(cand, root_py_present, f"scripts/{cand.name}", strict=strict)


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


def validate_cli_manifest(targets):
    """cli_manifest.py と CLI_FALLBACK_ALLOWED の自己整合性を検証する。"""
    commands_by_name = cli_manifest.command_map()
    cli_commands = cli_manifest.cli_commands_map()
    if not commands_by_name:
        raise ValueError("cli_manifest.COMMANDS が空です")
    valid_scopes = {"any", "product", *targets.keys()}
    for spec in cli_manifest.COMMANDS:
        if not isinstance(spec.name, str) or not NAME.fullmatch(spec.name):
            raise ValueError(f"cli_manifest[{spec.name!r}]: 不正なコマンド名です")
        if spec.scope not in valid_scopes:
            raise ValueError(f"cli_manifest[{spec.name}]: 未定義の scope が指定されています: {spec.scope}")
        if not isinstance(spec.rel_path, str) or "\\" in spec.rel_path:
            raise ValueError(
                f"cli_manifest[{spec.name}]: rel_path は skills/<skill>/scripts/<file> 形式にしてください: {spec.rel_path!r}"
            )
        parts = spec.rel_path.split("/")
        if (
            len(parts) != 4
            or parts[0] != "skills"
            or not NAME.fullmatch(parts[1])
            or parts[2] != "scripts"
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", parts[3])
        ):
            raise ValueError(
                f"cli_manifest[{spec.name}]: rel_path は skills/<skill>/scripts/<file> 形式にしてください: {spec.rel_path}"
            )
        # プロパティ評価で拡張子（.py / .sh）の妥当性を検証する
        _ = spec.interpreter
        if not isinstance(spec.pass_product_env, bool):
            raise ValueError(f"cli_manifest[{spec.name}]: pass_product_env は真偽値にしてください")
        if (
            not isinstance(spec.description, str)
            or not spec.description.strip()
            or "\n" in spec.description
            or "\r" in spec.description
        ):
            raise ValueError(f"cli_manifest[{spec.name}]: description は非空の1行文字列にしてください")

    for skill_name, allowed_scripts in CLI_FALLBACK_ALLOWED.items():
        unknown = set(allowed_scripts) - set(cli_commands)
        if unknown:
            raise ValueError(
                f"CLI_FALLBACK_ALLOWED[{skill_name}] に cli_manifest 未登録のスクリプトがあります: {sorted(unknown)}"
            )


def validate_cli_shared_parity(stage, targets, chosen, write_mode, root: Path, dist: Path, *, strict=False):
    """配布物内の実行先実在と CLI 製品間の共通リソース一致を検証する。"""
    cli_ids = [tid for tid, cfg in targets.items() if cfg.get("cli_host_commands")]

    # include_skills 未設定の CLI 製品では COMMANDS の全実行先が正本または配布物に実在することを確認
    for tid in cli_ids:
        if tid not in chosen or "include_skills" in targets[tid]:
            continue
        prod_stage = stage / tid
        for spec in cli_manifest.COMMANDS:
            if cli_manifest.is_command_for_product(spec, tid):
                parts = Path(spec.rel_path).parts
                skill_name = parts[1] if len(parts) >= 4 else ""
                script_name = Path(*parts[3:]) if len(parts) >= 4 else Path(spec.rel_path)
                root_cand = root / "scripts" / script_name
                if skill_name in CLI_FALLBACK_ALLOWED or not (root_cand.is_file() and not root_cand.is_symlink()):
                    target_file = prod_stage / spec.rel_path
                    if not target_file.is_file() or target_file.is_symlink():
                        raise ValueError(f"{tid}: cli_manifest[{spec.name}] の実行先が配布物にありません: {spec.rel_path}")
                elif (prod_stage / spec.rel_path).exists():
                    raise ValueError(
                        f"{tid}: cli_manifest[{spec.name}] のホスト専用スクリプトが不要に配布物へ複製されています: {spec.rel_path}"
                    )

    if len(cli_ids) < 2:
        return
    if write_mode and len(chosen) < len(targets):
        return
    product_roots = {}
    for tid in cli_ids:
        if tid in chosen:
            product_roots[tid] = stage / tid
        elif (dist / tid).is_dir():
            product_roots[tid] = dist / tid
    if len(product_roots) < 2:
        return

    def target_only_scripts(tid, skill_name):
        settings = root / "targets" / tid / "skills" / skill_name / "settings.toml"
        excluded = set()
        if settings.is_file():
            opts = read_toml(settings)
            excluded.update(opts.get("target_scripts", []))
            excluded.update(opts.get("shared_scripts", []))
        return excluded

    shared_skills = sorted(
        {
            spec.rel_path.split("/")[1]
            for spec in cli_manifest.COMMANDS
            if spec.scope in ("any", "product")
        }
    )
    if not shared_skills:
        raise ValueError("CLI 共通スクリプト一致検査の対象スキルが空です（cli_manifest の scope 定義を確認してください）")
    for skill_name in shared_skills:
        _assert_resource_parity(
            product_roots, skill_name, "scripts", "スクリプト", exclude_fn=target_only_scripts, show_diff=True, strict=strict
        )

    for skill_name in CLI_SHARED_ASSET_SKILLS:
        _assert_resource_parity(product_roots, skill_name, "assets", "アセット", strict=strict)
