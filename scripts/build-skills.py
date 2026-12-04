#!/usr/bin/env python3
"""共通原稿と対象製品の定義から dist を生成・照合する（保守用）。"""
import argparse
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


def render_skill(source, target, kind, output):
    meta, body = definition(source / "definition.md")
    name = meta["name"]
    native = target / "skills" / name
    options_file = native / "settings.toml"
    options = read_toml(options_file) if options_file.exists() else {}
    common_keys = {"references", "requires", "shared_scripts"}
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
    execution = native / "execution.md"
    slots = body.splitlines().count(SLOT)
    if slots != int(execution.is_file()) or body.count(SLOT) != slots:
        raise ValueError(f"{name}/{target.name}: 実行章と原稿の {SLOT} を1対1で指定してください")
    if slots:
        section = execution.read_text(encoding="utf-8").strip()
        if not section:
            raise ValueError(f"空の実行章: {execution}")
        body = body.replace(SLOT, section)
    dest = output / "skills" / name
    dest.mkdir(parents=True)
    header, ui = make_header(meta, options, kind)
    (dest / "SKILL.md").write_text(header + "\n" + body + "\n", encoding="utf-8")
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
        copy_file(target / "references" / entry, dest / "references" / entry)
    deps = set(names(meta.get("requires", []), "requires"))
    deps.update(names(options.get("requires", []), "requires"))
    return deps, names(options.get("agents", []), "agents")


def validate_links(output):
    for doc in output.rglob("*.md"):
        body = doc.read_text(encoding="utf-8")
        links = re.findall(r"\[[^]\n]*\]\(([^)\s]+)\)", body)
        if doc.name == "SKILL.md":
            links.extend(re.findall(r"\$\{CLAUDE_SKILL_DIR\}/([a-zA-Z0-9_./-]+\.(?:md|sh|py))", body))
            links.extend(re.findall(r"\x60((?:(?:\.\./)+[a-z0-9-]+/)?references/[a-zA-Z0-9_.-]+\.md)\x60", body))
        for link in links:
            path = link.partition("#")[0]
            if path and "://" not in path:
                resolved = (doc.parent / path).resolve()
                if not resolved.is_relative_to(output) or not resolved.exists():
                    raise ValueError(f"{doc.relative_to(output)}: 配布物内で参照できません: {link}")


def registry():
    result = {}
    aliases = {"all", "context-1m"}
    for config in sorted((ROOT / "targets").glob("*/target.toml")):
        target = read_toml(config)
        key, alias = target["id"], target["alias"]
        if key != config.parent.name or not NAME.fullmatch(key) or not NAME.fullmatch(alias) or alias in aliases:
            raise ValueError(f"{config}: 不正または重複した対象名です")
        result[key] = target
        aliases.add(alias)
    if not result:
        raise ValueError("対象製品がありません")
    return result


def registry_row(target):
    columns = [target["id"], target["alias"]]
    for group in ("skills", "agents"):
        locations = target[group]
        env = locations.get("env", "-")
        if env != "-" and not re.fullmatch(r"[A-Z][A-Z0-9_]*_(?:HOME|CONFIG_DIR)", env):
            raise ValueError(f"{target['id']}/{group}: 不正な環境変数")
        for key in ("default", "subdir"):
            if not re.fullmatch(r"\.?[a-z][a-z0-9-]*(?:/\.?[a-z][a-z0-9-]*)*", locations[key]):
                raise ValueError(f"{target['id']}/{group}: 不正な配置先")
        columns.extend([env, locations["default"], locations["subdir"]])
    return "\t".join(columns)


def render(target, output):
    source_dirs = {p.parent.name: p.parent for p in sorted((ROOT / "skills").glob("*/definition.md"))}
    if not source_dirs:
        raise ValueError("配布するスキルがありません")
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
        required, agents = render_skill(source, native, target["format"], output)
        missing = required - source_dirs.keys()
        if missing or name in required:
            raise ValueError(f"{name}: 不正な依存先: {sorted(missing or {name})}")
        for agent in sorted(set(agents)):
            if not (native / "agents" / agent).is_file():
                raise ValueError(f"{name}: 必須のサブエージェントがありません: {agent}")
    copy_resources(native / "agents", output / "agents")
    validate_links(output)
    files = [str(p.relative_to(output)) for p in regular_files(output)]
    (output / "files.txt").write_text("\n".join(files) + "\n", encoding="utf-8")


def inventory(directory, target):
    if target is None:
        return {p.relative_to(directory) for p in regular_files(directory)}
    paths = {p.relative_to(directory) for p in regular_files(directory / target)}
    registry_file = directory / "targets.tsv"
    if registry_file.is_symlink():
        raise ValueError(f"対象一覧には実ファイルを使ってください: {registry_file}")
    if registry_file.is_file():
        paths.add(Path("targets.tsv"))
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
        for key in chosen:
            render(targets[key], stage / key)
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
