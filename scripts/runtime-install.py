#!/usr/bin/env python3
"""agent-skills ランタイムのスナップショット配置・切替・診断を行う共通モジュール（Python 3.9 互換）。"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import shutil
import stat
import subprocess
import sys

TRUSTED_BIN_DIRS = (
    "/opt/homebrew/bin",
    "/usr/local/bin",
    "/usr/bin",
    "/bin",
)
PYTHON_CANDIDATES = (
    "python3",
    "python3.14",
    "python3.13",
    "python3.12",
    "python3.11",
    "python3.10",
    "python3.9",
)
SHEBANG_UNSAFE_RE = re.compile(r"[\s\x00-\x1f\x7f]")
GEN_DIR_RE = re.compile(r"^g\d{6}-\d{14}-[0-9a-f]{8}$")
STAGE_OR_CUR_RE = re.compile(r"^\.(?:stage|current)\.(\d+)\.[0-9a-f]{8}$")


def nearest_git_root(cwd: Path) -> Path | None:
    for candidate in (cwd, *cwd.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def _is_broad_root(candidate: Path) -> bool:
    if candidate == candidate.parent:
        return True
    try:
        home = Path.home()
        home_resolved = home.resolve()
        if home.is_relative_to(candidate) or home_resolved.is_relative_to(candidate):
            return True
    except (OSError, RuntimeError):
        pass
    return False


def forbidden_workspace_roots() -> list[Path]:
    roots: list[Path] = []
    try:
        cwd = Path.cwd()
        cwd_resolved = cwd.resolve()
        for base in (cwd, cwd_resolved):
            if not _is_broad_root(base):
                roots.append(base)
            git_root = nearest_git_root(base)
            if git_root is not None:
                if not _is_broad_root(git_root):
                    roots.append(git_root)
                try:
                    git_resolved = git_root.resolve()
                    if not _is_broad_root(git_resolved):
                        roots.append(git_resolved)
                except OSError:
                    pass
    except OSError:
        pass
    return roots


def _is_safe_owner_and_mode(st: os.stat_result, euid: int) -> bool:
    if st.st_uid not in (0, euid):
        return False
    if st.st_mode & 0o002:
        return False
    if st.st_uid != euid and (st.st_mode & 0o020):
        return False
    return True


def is_safe_exec_dir(raw_dir: str, *, check_workspace: bool = True) -> bool:
    if not raw_dir or not raw_dir.startswith("/"):
        return False
    candidate = Path(raw_dir)
    try:
        resolved = candidate.resolve(strict=True)
        st = os.stat(resolved)
    except OSError:
        return False
    if not stat.S_ISDIR(st.st_mode) or not _is_safe_owner_and_mode(st, os.geteuid()):
        return False
    if check_workspace:
        for root in forbidden_workspace_roots():
            if candidate.is_relative_to(root) or resolved.is_relative_to(root):
                return False
    return True


def is_safe_executable(path: Path, *, check_workspace: bool = False, require_trusted_dir: bool = False) -> bool:
    if not str(path).startswith("/"):
        return False
    if require_trusted_dir and str(path.parent) not in TRUSTED_BIN_DIRS:
        return False
    if not is_safe_exec_dir(str(path.parent), check_workspace=check_workspace):
        return False
    try:
        resolved = path.resolve(strict=True)
        st = os.stat(resolved)
    except OSError:
        return False
    if not stat.S_ISREG(st.st_mode):
        return False
    if not os.access(path, os.X_OK):
        return False
    return _is_safe_owner_and_mode(st, os.geteuid())


def probe_python39(candidate: Path, *, require_trusted_dir: bool = True) -> bool:
    if require_trusted_dir and candidate.name not in PYTHON_CANDIDATES:
        return False
    if not is_safe_executable(candidate, check_workspace=False, require_trusted_dir=require_trusted_dir):
        return False
    try:
        res = subprocess.run(
            [str(candidate), "-I", "-S", "-c", "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
        return res.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def probe_bash(candidate: Path, *, require_trusted_dir: bool = True) -> bool:
    if require_trusted_dir and candidate.name != "bash":
        return False
    if SHEBANG_UNSAFE_RE.search(str(candidate)):
        return False
    if not is_safe_executable(candidate, check_workspace=False, require_trusted_dir=require_trusted_dir):
        return False
    try:
        res = subprocess.run(
            [str(candidate), "-p", "-c", "exit 0"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            check=False,
        )
        return res.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def resolve_interpreters() -> tuple[str, str]:
    """ランチャーへ埋め込む安定パスを信頼済みディレクトリのみから探索する（PATH には依存しない）。"""
    python_bin = None
    for directory in TRUSTED_BIN_DIRS:
        if not is_safe_exec_dir(directory, check_workspace=False):
            continue
        for name in PYTHON_CANDIDATES:
            candidate = Path(directory) / name
            if probe_python39(candidate, require_trusted_dir=True):
                python_bin = str(candidate)
                break
        if python_bin:
            break
    if not python_bin:
        raise ValueError("信頼済みディレクトリに Python 3.9 以降が見つかりません")

    bash_bin = None
    for directory in TRUSTED_BIN_DIRS:
        if not is_safe_exec_dir(directory, check_workspace=False):
            continue
        candidate = Path(directory) / "bash"
        if probe_bash(candidate, require_trusted_dir=True):
            bash_bin = str(candidate)
            break
    if not bash_bin:
        raise ValueError("信頼済みディレクトリに実行可能な bash が見つかりません")
    return python_bin, bash_bin


@contextmanager
def runtime_lock(runtime_root: Path):
    """共有ランタイムルート単位の排他ロック（別 checkout からの同時導入・世代切替を直列化）。"""
    if runtime_root.is_symlink():
        raise ValueError(f"ランタイムルートには実ディレクトリを使ってください: {runtime_root}")
    runtime_root.mkdir(parents=True, exist_ok=True)
    lock_path = runtime_root / ".runtime.lock"
    stream = lock_path.open("a+b")
    try:
        if os.name != "nt":
            import fcntl

            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        try:
            if os.name != "nt":
                import fcntl

                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        finally:
            stream.close()


def validated_manifest_paths(product_dir: Path) -> list[str]:
    """書き込みやダイジェスト計算の前に files.txt と全対象パスの実在・安全性を検証する。"""
    manifest = product_dir / "files.txt"
    if manifest.is_symlink() or not manifest.is_file():
        raise ValueError(f"files.txt がありません: {manifest}")
    rel_paths = sorted(line for line in manifest.read_text(encoding="utf-8").splitlines() if line)
    if not rel_paths:
        raise ValueError(f"files.txt が空です: {manifest}")
    if len(rel_paths) != len(set(rel_paths)):
        raise ValueError(f"files.txt に重複パスがあります: {manifest}")
    root_resolved = product_dir.resolve()
    for rel in rel_paths:
        if rel.startswith("/") or "\t" in rel or "\r" in rel or "\0" in rel:
            raise ValueError(f"不正な配布パスです: {rel}")
        parts = Path(rel).parts
        if not parts or any(part in ("", ".", "..") for part in parts):
            raise ValueError(f"不正な配布パスです: {rel}")
        candidate = product_dir / rel
        if candidate.is_symlink() or not candidate.is_file():
            raise ValueError(f"配布ファイルがありません: {product_dir}/{rel}")
        resolved = candidate.resolve()
        if not resolved.is_relative_to(root_resolved):
            raise ValueError(f"配布ディレクトリ外を参照しています: {rel}")
    return rel_paths


def verify_git_manifest_matches_index(checkout: Path, product: str, rel_paths: list[str]) -> None:
    """Git checkout からコピーするときは files.txt と Git 追跡範囲の一致を保証する。"""
    if not (checkout / ".git").exists():
        return
    prefix = f"dist/{product}/"
    try:
        raw = subprocess.check_output(
            ["git", "-C", str(checkout), "ls-files", "-z", "--", prefix],
            stderr=subprocess.DEVNULL,
        )
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError(f"Git 追跡ファイル一覧を確認できません: dist/{product}") from error
    tracked: list[str] = []
    for item in raw.split(b"\0"):
        if not item:
            continue
        decoded = os.fsdecode(item)
        if not decoded.startswith(prefix):
            continue
        rel = decoded[len(prefix) :]
        if rel.startswith(("skills/", "agents/", "rules/")):
            tracked.append(rel)
    if sorted(tracked) != sorted(rel_paths):
        raise ValueError(f"dist/{product}/files.txt と Git 追跡ファイル一覧が一致しません")


def compute_tree_digest(product_dir: Path) -> str:
    rel_paths = validated_manifest_paths(product_dir)
    hasher = hashlib.sha256()
    for rel in rel_paths:
        target = product_dir / rel
        file_digest = hashlib.sha256(target.read_bytes()).hexdigest()
        hasher.update(rel.encode("utf-8"))
        hasher.update(b"\0")
        hasher.update(file_digest.encode("ascii"))
        hasher.update(b"\n")
    return hasher.hexdigest()


def load_targets_aliases(targets_tsv: Path) -> dict[str, str]:
    aliases: dict[str, str] = {}
    if not targets_tsv.is_file():
        return aliases
    for line in targets_tsv.read_text(encoding="utf-8").splitlines():
        if not line:
            continue
        cols = line.split("\t")
        if len(cols) >= 2:
            aliases[cols[0]] = cols[1]
    return aliases


def load_generation_state(gen_dir: Path) -> tuple[Path | None, dict]:
    owner_file = gen_dir / ".agent-skills-checkout"
    owner_path: Path | None = None
    if owner_file.is_file() and not owner_file.is_symlink():
        lines = owner_file.read_text(encoding="utf-8").splitlines()
        if lines and lines[0].strip():
            owner_path = Path(lines[0].strip())
    meta: dict = {}
    meta_file = gen_dir / ".agent-skills-meta"
    if meta_file.is_file() and not meta_file.is_symlink():
        try:
            loaded = json.loads(meta_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                meta = loaded
        except (OSError, json.JSONDecodeError):
            meta = {}
    return owner_path, meta


def load_current_state(runtime_root: Path) -> tuple[Path | None, Path | None, dict]:
    current_link = runtime_root / "current"
    if not current_link.is_dir():
        return None, None, {}
    current_dir = current_link.resolve()
    owner_path, meta = load_generation_state(current_dir)
    return current_dir, owner_path, meta


def checkout_exists(path: Path) -> bool:
    try:
        marker = path / ".agent-skills-root"
        return path.is_dir() and marker.is_file() and not marker.is_symlink()
    except OSError:
        return False


def _collect_missing_takeover_roots(meta: dict, *, exclude: set[str] | frozenset[str] = frozenset()) -> list[str]:
    roots: list[str] = []
    seen = set(exclude)
    for prev in meta.get("takeover_from", []):
        if isinstance(prev, str) and prev and prev not in seen and not checkout_exists(Path(prev)):
            seen.add(prev)
            roots.append(prev)
    return roots


def evaluate_ownership(runtime_root: Path, checkout: Path, takeover_runtime: bool) -> dict:
    current_dir, owner_path, meta = load_current_state(runtime_root)
    status = "empty"
    takeover_roots: list[str] = []
    if current_dir is not None:
        if owner_path is None:
            status = "takeover" if takeover_runtime else "corrupt"
        else:
            same_owner = False
            try:
                if owner_path.exists():
                    same_owner = owner_path.resolve() == checkout
            except OSError:
                same_owner = False
            if same_owner:
                status = "same"
                takeover_roots = _collect_missing_takeover_roots(meta)
            else:
                old_alive = checkout_exists(owner_path)
                if takeover_runtime:
                    if old_alive:
                        status = "other_alive"
                    else:
                        status = "takeover"
                        owner_str = str(owner_path)
                        takeover_roots = [owner_str, *_collect_missing_takeover_roots(meta, exclude={owner_str})]
                else:
                    status = "other_alive" if old_alive else "other_missing"

    return {
        "status": status,
        "owner": str(owner_path) if owner_path is not None else "",
        "generation": meta.get("generation", 0) if isinstance(meta.get("generation"), int) else 0,
        "installed_products": sorted(meta.get("products", {}).keys()) if isinstance(meta.get("products"), dict) else [],
        "takeover_roots": takeover_roots,
    }


def cmd_inspect_runtime(args: argparse.Namespace) -> int:
    runtime_root = Path(args.runtime_root)
    checkout = Path(args.checkout).resolve()
    payload = evaluate_ownership(runtime_root, checkout, args.takeover_runtime)
    if args.format == "kv":
        print(f"status\t{payload['status']}")
        print(f"owner\t{payload['owner']}")
        print(f"installed_products\t{','.join(payload['installed_products'])}")
        for item in payload["takeover_roots"]:
            print(f"takeover_root\t{item}")
    else:
        print(json.dumps(payload, ensure_ascii=False))
    return 0


def git_commit_or_archive(checkout: Path) -> str:
    if not (checkout / ".git").exists():
        return "archive"
    try:
        out = subprocess.check_output(
            ["git", "-C", str(checkout), "rev-parse", "--verify", "HEAD"],
            stderr=subprocess.DEVNULL,
        )
        return out.decode("ascii").strip()
    except (OSError, subprocess.CalledProcessError):
        return "archive"


def copy_product_dist(src_dir: Path, dst_dir: Path, *, git_checkout: Path | None = None, product: str = "") -> str:
    rel_paths = validated_manifest_paths(src_dir)
    if git_checkout is not None and product:
        verify_git_manifest_matches_index(git_checkout, product, rel_paths)
    dst_dir.mkdir(parents=True, exist_ok=True)
    manifest = src_dir / "files.txt"
    shutil.copyfile(manifest, dst_dir / "files.txt")
    (dst_dir / "files.txt").chmod(0o644)
    for rel in rel_paths:
        src = src_dir / rel
        dst = dst_dir / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        dst.chmod(0o755 if src.stat().st_mode & 0o111 else 0o644)
    return compute_tree_digest(dst_dir)


def _stage_checkout_product(checkout: Path, dist_dst: Path, prod: str, new_gen: int, commit: str) -> dict:
    digest = copy_product_dist(checkout / "dist" / prod, dist_dst / prod, git_checkout=checkout, product=prod)
    return {
        "updated_generation": new_gen,
        "commit": commit,
        "tree_digest": digest,
    }


def render_launcher(template_path: Path, bash_bin: str, python_bin: str, dispatch_path: Path) -> str:
    if SHEBANG_UNSAFE_RE.search(bash_bin):
        raise ValueError(f"shebang に使用できないパスです: {bash_bin}")
    if any(ch in python_bin for ch in ("\n", "\r", "\0")):
        raise ValueError(f"不正な Python パスです: {python_bin}")
    if any(ch in str(dispatch_path) for ch in ("\n", "\r", "\0")):
        raise ValueError(f"不正な dispatch パスです: {dispatch_path}")
    text = template_path.read_text(encoding="utf-8")
    return (
        text.replace("@BASH_BIN@", bash_bin)
        .replace("@PYTHON_BIN_QUOTED@", shlex.quote(python_bin))
        .replace("@DISPATCH_PATH_QUOTED@", shlex.quote(str(dispatch_path)))
    )


def cmd_stage(args: argparse.Namespace) -> int:
    checkout = Path(args.checkout).resolve()
    runtime_root = Path(args.runtime_root)
    if runtime_root.is_symlink():
        raise ValueError(f"ランタイムルートには実ディレクトリを使ってください: {runtime_root}")
    runtime_root.mkdir(parents=True, exist_ok=True)
    runtime_root_resolved = runtime_root.resolve()

    cli_targets = [x for x in args.cli_targets.split(",") if x]
    selected = sorted({x for x in args.selected.split(",") if x and x in cli_targets})
    if len(selected) != 1:
        raise ValueError("CLI 対象の選択製品は 1 つだけ指定してください")

    owner_pid = args.owner_pid if args.owner_pid and args.owner_pid > 0 else os.getpid()
    python_bin, bash_bin = resolve_interpreters()
    with runtime_lock(runtime_root_resolved):
        ownership = evaluate_ownership(runtime_root_resolved, checkout, args.takeover_runtime)
        if ownership["status"] not in ("empty", "same", "takeover"):
            raise ValueError(f"ランタイム所有権の確認に失敗しました（{ownership['status']}）")
        actual_takeover = ownership["status"] == "takeover"

        current_dir, owner_path, prev_meta = load_current_state(runtime_root_resolved)
        prev_gen = prev_meta.get("generation", 0) if isinstance(prev_meta.get("generation"), int) else 0
        new_gen = prev_gen + 1
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")
        gen_id = f"g{new_gen:06d}-{stamp}-{secrets.token_hex(4)}"
        final_dir = runtime_root_resolved / gen_id

        stage_dir = runtime_root_resolved / f".stage.{owner_pid}.{secrets.token_hex(4)}"
        stage_dir.mkdir(parents=True, exist_ok=False)
        try:
            commit = git_commit_or_archive(checkout)
            dist_dst = stage_dir / "dist"
            dist_dst.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(checkout / "dist/targets.tsv", dist_dst / "targets.tsv")
            shutil.copyfile(checkout / "dist/cli-targets.txt", dist_dst / "cli-targets.txt")

            prod = selected[0]
            products_meta: dict[str, dict] = {
                prod: _stage_checkout_product(checkout, dist_dst, prod, new_gen, commit)
            }
            latest_product = prod

            takeover_from: list[str] = []
            if actual_takeover and owner_path is not None and not checkout_exists(owner_path):
                takeover_from.append(str(owner_path))
            takeover_from.extend(_collect_missing_takeover_roots(prev_meta, exclude=set(takeover_from)))

            (stage_dir / ".agent-skills-checkout").write_text(f"{checkout}\n", encoding="utf-8")
            meta_obj = {
                "generation": new_gen,
                "generation_id": gen_id,
                "commit": commit,
                "products": products_meta,
                "takeover_from": takeover_from,
            }
            (stage_dir / ".agent-skills-meta").write_text(
                json.dumps(meta_obj, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

            bin_dir = stage_dir / "bin"
            bin_dir.mkdir(parents=True, exist_ok=True)
            dispatch_dst = bin_dir / "dispatch.py"
            shutil.copyfile(checkout / "scripts/agent-skills-dispatch.py", dispatch_dst)
            dispatch_dst.chmod(0o644)

            aliases = load_targets_aliases(checkout / "dist/targets.tsv")
            config_obj = {
                "runtime_dir": str(final_dir),
                "checkout_dir": str(checkout),
                "python_bin": python_bin,
                "bash_bin": bash_bin,
                "generation": new_gen,
                "generation_id": gen_id,
                "commit": commit,
                "cli_products": sorted(cli_targets),
                "installed_products": sorted(products_meta.keys()),
                "latest_product": latest_product,
                "aliases": {p: aliases.get(p, p) for p in cli_targets},
            }
            (bin_dir / "config.json").write_text(
                json.dumps(config_obj, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

            launcher_text = render_launcher(
                checkout / "scripts/agent-skills.in",
                bash_bin,
                python_bin,
                final_dir / "bin/dispatch.py",
            )
            launcher_dst = bin_dir / "agent-skills"
            launcher_dst.write_text(launcher_text, encoding="utf-8")
            launcher_dst.chmod(0o755)
        except Exception:
            shutil.rmtree(stage_dir, ignore_errors=True)
            raise

    if args.format == "kv":
        print(f"stage_dir\t{stage_dir}")
        print(f"generation_id\t{gen_id}")
    else:
        print(
            json.dumps(
                {
                    "stage_dir": str(stage_dir),
                    "generation_id": gen_id,
                    "generation": new_gen,
                    "final_dir": str(final_dir),
                },
                ensure_ascii=False,
            )
        )
    return 0


def _pid_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _is_active_temp_entry(name: str) -> bool:
    match = STAGE_OR_CUR_RE.fullmatch(name)
    if match:
        return _pid_is_alive(int(match.group(1)))
    return False


def _replace_symlink_atomic(target: str, link_path: Path, temp_prefix: str) -> None:
    tmp_link = link_path.parent / f"{temp_prefix}.{os.getpid()}.{secrets.token_hex(4)}"
    os.symlink(target, tmp_link)
    try:
        os.replace(tmp_link, link_path)
    except Exception:
        try:
            tmp_link.unlink()
        except OSError:
            pass
        raise


def _entry_allowed_targets(runtime_root_raw: Path, runtime_root: Path | None = None) -> set[str]:
    targets = {str(runtime_root_raw / "current/bin/agent-skills")}
    if runtime_root is not None:
        targets.add(str(runtime_root / "current/bin/agent-skills"))
    else:
        try:
            targets.add(str(runtime_root_raw.resolve() / "current/bin/agent-skills"))
        except OSError:
            pass
    return targets


def _validate_entry_symlink_locked(runtime_root_raw: Path, runtime_root: Path, bin_dir: Path) -> str | None:
    """ランタイム切替前後にロック内で入口 symlink の衝突を検証し、既存リンク先（未配置時は None）を返す。"""
    entry_link = bin_dir / "agent-skills"
    allowed_targets = _entry_allowed_targets(runtime_root_raw, runtime_root)
    if entry_link.is_symlink():
        current_target = os.readlink(entry_link)
        if current_target not in allowed_targets:
            raise ValueError(
                f"{entry_link} は別の場所へのリンクです（{current_target}）。衝突を避けるため停止しました"
            )
        return current_target
    if entry_link.exists():
        raise ValueError(f"{entry_link} に既存のファイルまたはディレクトリがあります。衝突を避けるため停止しました")
    return None


def _sync_entry_symlink_locked(runtime_root_raw: Path, runtime_root: Path, bin_dir: Path) -> str:
    """ランタイム切替後にロック内で入口 symlink を原子的に配置する。"""
    bin_dir.mkdir(parents=True, exist_ok=True)
    current_target = _validate_entry_symlink_locked(runtime_root_raw, runtime_root, bin_dir)
    entry_link = bin_dir / "agent-skills"
    expected_target = str(runtime_root / "current/bin/agent-skills")
    if current_target is not None:
        if current_target == expected_target and entry_link.exists():
            return "linked"
        _replace_symlink_atomic(expected_target, entry_link, ".agent-skills")
        return "relinked"
    os.symlink(expected_target, entry_link)
    return "added"


def _cleanup_stale_temp_entries(runtime_root: Path, *, exclude: set[str] | frozenset[str] = frozenset()) -> bool:
    removed = False
    for child in runtime_root.iterdir():
        if child.name in exclude or not STAGE_OR_CUR_RE.fullmatch(child.name):
            continue
        if _is_active_temp_entry(child.name):
            continue
        if child.is_symlink() or child.is_file():
            try:
                child.unlink()
                removed = True
            except OSError:
                pass
        elif child.is_dir():
            shutil.rmtree(child, ignore_errors=True)
            removed = True
    return removed


def _owner_in_allowed(owner_path: Path | None, allowed_owners: set[str]) -> bool:
    if owner_path is None:
        return False
    if str(owner_path) in allowed_owners:
        return True
    try:
        return str(owner_path.resolve()) in allowed_owners
    except OSError:
        return False


def _allowed_owners_for_cleanup(checkout: Path, ownership: dict, cur_owner_path: Path | None) -> set[str]:
    allowed_owners: set[str] = {str(checkout)}
    status = ownership.get("status")
    if status == "same" or (status == "takeover" and cur_owner_path is not None and not checkout_exists(cur_owner_path)):
        for root_str in ownership.get("takeover_roots", []):
            if not root_str:
                continue
            candidate = Path(root_str)
            if not checkout_exists(candidate):
                allowed_owners.add(root_str)
                try:
                    allowed_owners.add(str(candidate.resolve()))
                except OSError:
                    pass
    return allowed_owners


def _emit_deactivate_result(fmt: str, status: str, *, entry_removed: bool = False, runtime_removed: bool = False, owner: str = "") -> None:
    if fmt == "kv":
        print(f"status\t{status}")
        print(f"entry_removed\t{1 if entry_removed else 0}")
        print(f"runtime_removed\t{1 if runtime_removed else 0}")
        if owner:
            print(f"owner\t{owner}")
    elif status.startswith("skipped:"):
        reason = status.split(":", 1)[1]
        print(f"skipped\t{reason}\t{owner}")
    else:
        print(status)


def _generation_is_clean_owned(gen_dir: Path, allowed_owners: set[str]) -> bool:
    child_owner, child_meta = load_generation_state(gen_dir)
    if not _owner_in_allowed(child_owner, allowed_owners):
        return False
    meta_file = gen_dir / ".agent-skills-meta"
    if meta_file.is_symlink() or not meta_file.is_file() or not child_meta:
        return False
    return True


def cmd_deactivate(args: argparse.Namespace) -> int:
    runtime_root_raw = Path(args.runtime_root)
    if runtime_root_raw.is_symlink():
        raise ValueError(f"ランタイムルートには実ディレクトリを使ってください: {runtime_root_raw}")
    checkout = Path(args.checkout).resolve()
    bin_dir = Path(args.bin_dir) if args.bin_dir else None
    entry_link = bin_dir / "agent-skills" if bin_dir is not None else None
    allowed_targets = _entry_allowed_targets(runtime_root_raw)
    fmt = args.format

    if not runtime_root_raw.exists():
        if entry_link is not None and entry_link.is_symlink():
            try:
                current_target = os.readlink(entry_link)
            except OSError:
                current_target = ""
            if current_target in allowed_targets and not entry_link.exists():
                entry_link.unlink()
                _emit_deactivate_result(fmt, "removed", entry_removed=True)
                return 0
        _emit_deactivate_result(fmt, "noop")
        return 0

    if not runtime_root_raw.is_dir():
        raise ValueError(f"ランタイムルートには実ディレクトリを使ってください: {runtime_root_raw}")

    runtime_root = runtime_root_raw.resolve()
    allowed_targets = _entry_allowed_targets(runtime_root_raw, runtime_root)

    with runtime_lock(runtime_root):
        ownership = evaluate_ownership(runtime_root, checkout, args.takeover_runtime)
        status = ownership["status"]
        owner = ownership["owner"]
        if status in ("other_alive", "other_missing", "corrupt"):
            _emit_deactivate_result(fmt, f"skipped:{status}", owner=owner)
            return 0

        current_dir, cur_owner_path, _ = load_current_state(runtime_root)
        # current が実在するのに所有元メタデータが欠損している（corrupt + --takeover-runtime）場合は保護する
        if status == "takeover" and current_dir is not None and cur_owner_path is None:
            _emit_deactivate_result(fmt, "skipped:corrupt")
            return 0

        allowed_owners = _allowed_owners_for_cleanup(checkout, ownership, cur_owner_path)
        current_target_name = current_dir.name if current_dir is not None else None

        entry_removed = False
        runtime_removed = False
        if entry_link is not None and entry_link.is_symlink():
            try:
                current_target = os.readlink(entry_link)
            except OSError:
                current_target = ""
            if current_target in allowed_targets:
                entry_link.unlink()
                entry_removed = True

        # 先に current 以外の自管理世代を削除し、中断しても current 経由で引き継ぎ根拠を維持できるようにする
        for child in runtime_root.iterdir():
            if child.name in ("current", ".runtime.lock") or child.name == current_target_name:
                continue
            if GEN_DIR_RE.fullmatch(child.name) and child.is_dir() and not child.is_symlink():
                if _generation_is_clean_owned(child, allowed_owners):
                    shutil.rmtree(child)
                    runtime_removed = True

        current_link = runtime_root / "current"
        if current_link.is_symlink():
            try:
                cur_link_target = os.readlink(current_link)
            except OSError:
                cur_link_target = ""
            is_managed_current_target = bool(GEN_DIR_RE.fullmatch(cur_link_target))
            broken_managed_current = not current_link.exists() and is_managed_current_target
            if is_managed_current_target and (
                broken_managed_current
                or status == "same"
                or (status == "takeover" and _owner_in_allowed(cur_owner_path, allowed_owners))
            ):
                current_link.unlink()
                runtime_removed = True

        if (
            current_dir is not None
            and current_dir.parent == runtime_root
            and current_dir.is_dir()
            and not current_dir.is_symlink()
        ):
            if GEN_DIR_RE.fullmatch(current_dir.name) and _generation_is_clean_owned(current_dir, allowed_owners):
                shutil.rmtree(current_dir)
                runtime_removed = True

        if _cleanup_stale_temp_entries(runtime_root):
            runtime_removed = True

    overall = "removed" if (entry_removed or runtime_removed) else "noop"
    _emit_deactivate_result(fmt, overall, entry_removed=entry_removed, runtime_removed=runtime_removed)
    return 0


def cmd_activate(args: argparse.Namespace) -> int:
    runtime_root_raw = Path(args.runtime_root)
    if runtime_root_raw.is_symlink():
        raise ValueError(f"ランタイムルートには実ディレクトリを使ってください: {runtime_root_raw}")
    runtime_root = runtime_root_raw.resolve()
    stage_dir = Path(args.stage_dir).resolve()
    gen_id = args.generation_id
    if not GEN_DIR_RE.fullmatch(gen_id):
        raise ValueError(f"不正な世代 ID です: {gen_id}")
    checkout = Path(args.checkout).resolve()
    final_dir = runtime_root / gen_id

    with runtime_lock(runtime_root):
        ownership = evaluate_ownership(runtime_root, checkout, args.takeover_runtime)
        if ownership["status"] not in ("empty", "same", "takeover"):
            raise ValueError(
                f"切替直前のランタイム所有権確認に失敗しました（{ownership['status']} / {ownership['owner']}）"
            )
        if args.bin_dir:
            _validate_entry_symlink_locked(runtime_root_raw, runtime_root, Path(args.bin_dir))

        _, cur_owner_path, _ = load_current_state(runtime_root)
        allowed_owners = _allowed_owners_for_cleanup(checkout, ownership, cur_owner_path)

        prev_target_name: str | None = None
        current_link = runtime_root / "current"
        if current_link.is_symlink():
            try:
                prev_target_name = current_link.resolve().name
            except OSError:
                prev_target_name = None

        os.rename(stage_dir, final_dir)
        _replace_symlink_atomic(gen_id, current_link, ".current")

        entry_action = ""
        if args.bin_dir:
            entry_action = _sync_entry_symlink_locked(runtime_root_raw, runtime_root, Path(args.bin_dir))

        keep = {gen_id}
        if prev_target_name:
            keep.add(prev_target_name)
        _cleanup_stale_temp_entries(runtime_root, exclude=keep)
        for child in runtime_root.iterdir():
            if child.name in ("current", ".runtime.lock") or child.name in keep:
                continue
            if GEN_DIR_RE.fullmatch(child.name) and child.is_dir() and not child.is_symlink():
                if _generation_is_clean_owned(child, allowed_owners):
                    shutil.rmtree(child, ignore_errors=True)
    if entry_action:
        print(entry_action)
    return 0


def find_in_path_readonly(path_value: str, name: str) -> str | None:
    if not path_value:
        return None
    for entry in path_value.split(os.pathsep):
        directory = entry or "."
        candidate = os.path.join(directory, name)
        try:
            st = os.stat(candidate)
        except OSError:
            continue
        if stat.S_ISREG(st.st_mode) and os.access(candidate, os.X_OK):
            return candidate
    return None


def _own_snapshot_generation_dir(runtime_root: Path) -> Path | None:
    """実行中の runtime-install.py 自身がスナップショット世代配下に置かれている場合のみその世代を返す。"""
    try:
        self_path = Path(__file__).resolve()
        rr_resolved = runtime_root.resolve()
    except OSError:
        return None
    if not self_path.is_relative_to(rr_resolved):
        return None
    rel = self_path.relative_to(rr_resolved)
    if rel.parts and GEN_DIR_RE.fullmatch(rel.parts[0]):
        candidate = rr_resolved / rel.parts[0]
        if candidate.is_dir() and not candidate.is_symlink():
            return candidate
    return None


def cmd_diagnose(args: argparse.Namespace) -> int:
    print()
    print("### 専用 CLI (`agent-skills`)")
    print()
    try:
        return _diagnose_impl(args)
    except Exception as error:
        print("- 状態: ⚠️ 要確認")
        print(f"  - 診断中にエラーが発生しました: {error}")
        return 0


def _caller_path() -> str:
    caller_path = os.environ.get("AGENT_SKILLS_CALLER_PATH")
    return os.environ.get("PATH", "") if caller_path is None else caller_path


def _diagnose_impl(args: argparse.Namespace) -> int:
    product = args.product
    checkout = Path(args.checkout).resolve()
    runtime_root = Path(args.runtime_root)
    bin_dir = Path(args.bin_dir)
    alias = args.alias
    caller_path = _caller_path()

    entry_link = bin_dir / "agent-skills"
    expected_link_target = runtime_root / "current/bin/agent-skills"

    # 自身がスナップショット世代配下から実行された場合は必ず自身の世代のみを照合し、
    # 環境変数による別ランタイム差し替えを許さない。直接 checkout 実行時は current を照合する。
    own_gen = _own_snapshot_generation_dir(runtime_root)
    if own_gen is not None:
        active_dir: Path | None = own_gen
        owner_path, meta = load_generation_state(own_gen)
    else:
        active_dir, owner_path, meta = load_current_state(runtime_root)

    issues: list[str] = []
    entry_ok = False
    if not entry_link.exists() and not entry_link.is_symlink():
        issues.append(f"未配置: `{entry_link}` がありません（メイン checkout で `scripts/link-skills.sh --{alias}` を実行してください）。")
    elif not entry_link.is_symlink():
        issues.append(f"別実体衝突: `{entry_link}` が自管理リンクではない通常ファイルです。退避または削除後に `scripts/link-skills.sh --{alias}` を実行してください。")
    else:
        raw_target = os.readlink(entry_link)
        expected_variants = {str(expected_link_target)}
        try:
            expected_variants.add(str(runtime_root.resolve() / "current/bin/agent-skills"))
        except OSError:
            pass
        if raw_target not in expected_variants:
            issues.append(f"別リンク衝突: `{entry_link}` が `{raw_target}` を指しています（期待: `{expected_link_target}`）。")
        elif not entry_link.exists():
            issues.append(f"リンク切れ: `{entry_link}` の先 `{raw_target}` が見つかりません。`scripts/link-skills.sh --{alias}` で再作成してください。")
        else:
            entry_ok = True

    first_in_path = find_in_path_readonly(caller_path, "agent-skills")
    if first_in_path is None:
        default_bin = Path(os.environ.get("HOME", "")) / ".local/bin" if os.environ.get("HOME") else None
        path_hint = "$HOME/.local/bin" if default_bin is not None and bin_dir == default_bin else str(bin_dir)
        issues.append(
            f"`PATH` 外: 呼び出し元の `PATH` から `agent-skills` が見つかりません。"
            f"`~/.zshenv`（bash は `~/.bashrc` 等）へ `export PATH=\"{path_hint}:$PATH\"` を追加してください。"
        )
    elif entry_ok:
        try:
            same_file = os.path.samefile(first_in_path, entry_link)
        except OSError:
            same_file = False
        if not same_file:
            issues.append(
                f"別実体優先: `PATH` 上で `{first_in_path}` が自管理 `{entry_link}` より先に解決されます。"
                f"`PATH` の順序を確認してください。"
            )

    if active_dir is None:
        issues.append(f"ランタイム未配置: `{runtime_root}/current` が見つかりません。")
    else:
        if owner_path is None:
            issues.append("ランタイム異常: `.agent-skills-checkout` がありません。")
        else:
            try:
                owner_matches = owner_path.exists() and owner_path.resolve() == checkout
            except OSError:
                owner_matches = False
            if not owner_matches:
                issues.append(f"別 checkout のランタイムです（登録先: `{owner_path}` / 現在: `{checkout}`）。")

        # ランチャー・ディスパッチャ・設定の実在と非 symlink を確認
        for rel_bin in ("bin/agent-skills", "bin/dispatch.py", "bin/config.json"):
            bin_file = active_dir / rel_bin
            if bin_file.is_symlink() or not bin_file.is_file():
                issues.append(f"スナップショット破損: `{rel_bin}` が見つかりません（`scripts/link-skills.sh --{alias}` で再構築してください）。")

        config_path = active_dir / "bin/config.json"
        if config_path.is_file() and not config_path.is_symlink():
            try:
                cfg = json.loads(config_path.read_text(encoding="utf-8"))
                if not isinstance(cfg, dict):
                    raise ValueError("config.json がオブジェクトではありません")
                py_bin = cfg.get("python_bin", "")
                sh_bin = cfg.get("bash_bin", "")
                if not isinstance(py_bin, str) or not py_bin or not probe_python39(Path(py_bin), require_trusted_dir=True):
                    issues.append(f"埋め込み Python が利用できないか信頼済みディレクトリ外です: `{py_bin}`（`scripts/link-skills.sh --{alias}` で再リンクしてください）。")
                if not isinstance(sh_bin, str) or not sh_bin or not probe_bash(Path(sh_bin), require_trusted_dir=True):
                    issues.append(f"埋め込み Bash が利用できないか信頼済みディレクトリ外です: `{sh_bin}`（`scripts/link-skills.sh --{alias}` で再リンクしてください）。")
            except (OSError, ValueError, json.JSONDecodeError):
                issues.append("ランタイム設定 `bin/config.json` を読み取れません。")

        products = meta.get("products", {}) if isinstance(meta.get("products"), dict) else {}
        prod_meta = products.get(product)
        if not isinstance(prod_meta, dict):
            issues.append(f"スナップショット未導入: `{product}` がランタイムに含まれていません（`scripts/link-skills.sh --{alias}` を実行してください）。")
        else:
            try:
                snap_actual_digest = compute_tree_digest(active_dir / "dist" / product)
                snap_meta_digest = prod_meta.get("tree_digest", "")
                if snap_actual_digest != snap_meta_digest:
                    issues.append(
                        f"スナップショット破損: `{active_dir}/dist/{product}` の実ファイルが配置時ダイジェストと一致しません。"
                        f"`scripts/link-skills.sh --{alias}` で再構築してください。"
                    )
                else:
                    try:
                        checkout_digest = compute_tree_digest(checkout / "dist" / product)
                        if snap_actual_digest != checkout_digest:
                            issues.append(
                                f"世代乖離: メイン checkout の `dist/{product}` とスナップショット（世代 {meta.get('generation', '?')}）が一致しません。"
                                f"`scripts/link-skills.sh --{alias}` で再同期してください。"
                            )
                    except ValueError as error:
                        issues.append(f"checkout 側 `dist/{product}` の照合不可: {error}")
            except ValueError as error:
                issues.append(f"スナップショット破損: {error}")

    if not issues:
        gen = meta.get("generation", "?")
        commit = str(meta.get("commit", "?"))[:12]
        print(f"- 状態: ✅ 正常（`{entry_link}` / 世代 {gen} / {commit}）")
        print(f"- `PATH` 解決: `{first_in_path}`")
    else:
        print("- 状態: ⚠️ 要確認")
        for item in issues:
            print(f"  - {item}")
    return 0


def cmd_check_path_shadow(args: argparse.Namespace) -> int:
    caller_path = _caller_path()
    entry = Path(args.entry)
    first = find_in_path_readonly(caller_path, "agent-skills")
    if first is None:
        print("NOT_IN_PATH")
        return 0
    try:
        if os.path.samefile(first, entry):
            print(f"OK\t{first}")
            return 0
    except OSError:
        pass
    print(f"SHADOWED\t{first}")
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_safe = sub.add_parser("is-safe-exec-dir")
    p_safe.add_argument("directory")

    p_inspect = sub.add_parser("inspect-runtime")
    p_inspect.add_argument("--runtime-root", required=True)
    p_inspect.add_argument("--checkout", required=True)
    p_inspect.add_argument("--takeover-runtime", action="store_true")
    p_inspect.add_argument("--format", choices=("json", "kv"), default="json")

    p_stage = sub.add_parser("stage")
    p_stage.add_argument("--checkout", required=True)
    p_stage.add_argument("--runtime-root", required=True)
    p_stage.add_argument("--selected", required=True)
    p_stage.add_argument("--cli-targets", required=True)
    p_stage.add_argument("--owner-pid", type=int, default=0)
    p_stage.add_argument("--takeover-runtime", action="store_true")
    p_stage.add_argument("--format", choices=("json", "kv"), default="json")

    p_act = sub.add_parser("activate")
    p_act.add_argument("--runtime-root", required=True)
    p_act.add_argument("--stage-dir", required=True)
    p_act.add_argument("--generation-id", required=True)
    p_act.add_argument("--checkout", required=True)
    p_act.add_argument("--bin-dir", default="")
    p_act.add_argument("--takeover-runtime", action="store_true")

    p_deact = sub.add_parser("deactivate")
    p_deact.add_argument("--runtime-root", required=True)
    p_deact.add_argument("--checkout", required=True)
    p_deact.add_argument("--bin-dir", default="")
    p_deact.add_argument("--takeover-runtime", action="store_true")
    p_deact.add_argument("--format", choices=("text", "kv"), default="text")

    p_diag = sub.add_parser("diagnose")
    p_diag.add_argument("--product", required=True)
    p_diag.add_argument("--checkout", required=True)
    p_diag.add_argument("--runtime-root", required=True)
    p_diag.add_argument("--bin-dir", required=True)
    p_diag.add_argument("--alias", required=True)

    p_shadow = sub.add_parser("check-path-shadow")
    p_shadow.add_argument("--entry", required=True)

    args = parser.parse_args(argv)
    try:
        if args.command == "is-safe-exec-dir":
            return 0 if is_safe_exec_dir(args.directory, check_workspace=True) else 1
        if args.command == "inspect-runtime":
            return cmd_inspect_runtime(args)
        if args.command == "stage":
            return cmd_stage(args)
        if args.command == "activate":
            return cmd_activate(args)
        if args.command == "deactivate":
            return cmd_deactivate(args)
        if args.command == "diagnose":
            return cmd_diagnose(args)
        if args.command == "check-path-shadow":
            return cmd_check_path_shadow(args)
    except (OSError, ValueError) as error:
        print(f"エラー: {error}", file=sys.stderr)
        return 1
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
