"""配布メタデータ（dist/targets.tsv・files.txt）と配置先パスを検証・解決する（Python 3.9 互換・純粋関数）。"""
from __future__ import annotations

import os
from pathlib import Path
import re

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
TARGET_ENV_RE = re.compile(r"^[A-Z][A-Z0-9_]*_(?:HOME|CONFIG_DIR)$")
TARGET_PATH_RE = re.compile(r"^\.?[a-z][a-z0-9-]*(?:/\.?[a-z][a-z0-9-]*)*$")
TARGET_RULES_SUBDIR_RE = re.compile(r"^\.?[A-Za-z0-9][A-Za-z0-9_.-]*(?:/\.?[A-Za-z0-9][A-Za-z0-9_.-]*)*$")


class CatalogError(ValueError):
    """配布メタデータの破損・形式不正・シンボリックリンク不正を表す例外。"""


def parse_targets_tsv(targets_tsv: Path) -> list[dict[str, str]] | None:
    """targets.tsv を検証して読み込む。ファイル不在時は None、破損・不正時は CatalogError を送出する。"""
    if targets_tsv.is_symlink():
        raise CatalogError(f"{targets_tsv} にはシンボリックリンクではなく実ファイルを使ってください。")
    if not targets_tsv.exists():
        return None
    if not targets_tsv.is_file():
        raise CatalogError(f"{targets_tsv} が通常ファイルではありません。")
    try:
        raw = targets_tsv.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise CatalogError(f"{targets_tsv} を読み込めません: {exc}") from exc
    if "\r" in raw:
        raise CatalogError(f"{targets_tsv} に不正な改行コード（CR）が含まれています。")
    rows: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    seen_aliases: set[str] = set()
    for line in raw.split("\n"):
        if not line:
            continue
        cols = line.split("\t")
        if any(col == "" for col in cols):
            raise CatalogError(f"{targets_tsv} に空の列があります。")
        if len(cols) < 8 or len(cols) > 12:
            raise CatalogError(f"{targets_tsv} の列数が不正です。")
        while len(cols) < 12:
            cols.append("-")
        tid, alias, se, sd, ss, ae, ad, ass, re_env, rd, rs, rm = cols
        valid = (
            bool(SAFE_ID_RE.fullmatch(tid))
            and bool(SAFE_ID_RE.fullmatch(alias))
            and (se == "-" or bool(TARGET_ENV_RE.fullmatch(se)))
            and (ae == "-" or bool(TARGET_ENV_RE.fullmatch(ae)))
            and (re_env == "-" or bool(TARGET_ENV_RE.fullmatch(re_env)))
            and bool(TARGET_PATH_RE.fullmatch(sd))
            and bool(TARGET_PATH_RE.fullmatch(ss))
            and bool(TARGET_PATH_RE.fullmatch(ad))
            and bool(TARGET_PATH_RE.fullmatch(ass))
            and (
                rm == "-"
                or (
                    rm in ("link", "marker")
                    and bool(TARGET_PATH_RE.fullmatch(rd))
                    and bool(TARGET_RULES_SUBDIR_RE.fullmatch(rs))
                )
            )
        )
        if not valid:
            raise CatalogError(f"{targets_tsv} に不正な target 設定があります。")
        if tid in seen_ids or alias in seen_aliases:
            raise CatalogError(f"{targets_tsv} に重複した target 設定があります。")
        seen_ids.add(tid)
        seen_aliases.add(alias)
        rows.append(
            {
                "id": tid,
                "alias": alias,
                "skills_env": se,
                "skills_default": sd,
                "skills_subdir": ss,
                "agents_env": ae,
                "agents_default": ad,
                "agents_subdir": ass,
                "rules_env": re_env,
                "rules_default": rd,
                "rules_subdir": rs,
                "rules_mode": rm,
            }
        )
    if not rows:
        raise CatalogError(f"{targets_tsv} に配布先がありません。")
    return rows


def load_target_row(targets_tsv: Path, target_id: str) -> dict[str, str] | None:
    """targets.tsv から指定 target_id の行を返す。ファイル不在または未登録時は None。"""
    rows = parse_targets_tsv(targets_tsv)
    if rows is None:
        return None
    for row in rows:
        if row["id"] == target_id:
            return row
    return None


def resolve_destination(env_name: str, default_rel: str, subdir: str) -> Path | None:
    """環境変数または HOME 既定値から導入先ディレクトリを解決する。"""
    if env_name != "-" and os.environ.get(env_name):
        base = os.environ[env_name].rstrip("/")
    elif os.environ.get("HOME"):
        base = os.environ["HOME"].rstrip("/") + "/" + default_rel
    else:
        return None
    return Path(f"{base}/{subdir}")


def resolve_bin_dir() -> Path | None:
    """専用 CLI の配置先ディレクトリを解決する。"""
    bin_env = os.environ.get("AGENT_SKILLS_BIN_DIR", "").rstrip("/")
    if bin_env:
        return Path(bin_env)
    home = os.environ.get("HOME", "").rstrip("/")
    if home:
        return Path(f"{home}/.local/bin")
    return None


def is_safe_rel_path(rel: str) -> bool:
    """配布物内の相対パスが安全（絶対パス・トラバーサル・制御文字なし）か判定する。"""
    if not rel or rel.startswith("/") or "\t" in rel or "\r" in rel or "\0" in rel:
        return False
    parts = Path(rel).parts
    return bool(parts) and all(part not in ("", ".", "..") for part in parts)


def package_entries(repo_root: Path, target_id: str) -> list[tuple[str, str]] | None:
    """dist/<target_id>/files.txt と実ファイルを照合し、(kind, name) 一覧を返す。

    files.txt が未取得（不在）の場合は None を返し、シンボリックリンク・破損・構成不一致時は CatalogError を送出する。
    """
    if not SAFE_ID_RE.fullmatch(target_id):
        raise CatalogError(f"不正な製品 ID です: {target_id}")
    dist_dir = repo_root / "dist"
    base = dist_dir / target_id
    manifest = base / "files.txt"
    try:
        if dist_dir.is_symlink() or base.is_symlink() or manifest.is_symlink():
            raise CatalogError(f"{target_id} の配布目録を取得してください: dist/{target_id}/files.txt")
        if (dist_dir.exists() and not dist_dir.is_dir()) or (base.exists() and not base.is_dir()):
            raise CatalogError(f"{target_id} の配布ディレクトリが不正です: dist/{target_id}")
        if not manifest.exists():
            return None
        if not manifest.is_file() or manifest.stat().st_size == 0:
            raise CatalogError(f"{target_id} の配布目録を取得してください: dist/{target_id}/files.txt")

        raw_manifest = manifest.read_text(encoding="utf-8")
        expected = sorted(line for line in raw_manifest.splitlines() if line)

        actual: list[str] = []
        for folder in ("skills", "agents", "rules"):
            root_sub = base / folder
            if root_sub.is_symlink():
                actual.append(folder)
                continue
            if not root_sub.exists():
                continue
            for walk_root, dirs, files in os.walk(root_sub, followlinks=False):
                walk_path = Path(walk_root)
                for dirname in list(dirs):
                    if (walk_path / dirname).is_symlink():
                        actual.append((walk_path / dirname).relative_to(base).as_posix())
                        dirs.remove(dirname)
                for filename in files:
                    actual.append((walk_path / filename).relative_to(base).as_posix())
    except (OSError, UnicodeDecodeError) as exc:
        raise CatalogError(f"{target_id} の配布目録を読み込めません: {exc}") from exc
    actual.sort()

    if not expected or expected != actual:
        raise CatalogError(f"{target_id} の配布ファイルが不足しているか、配布外のファイルがあります。")

    entries: list[tuple[str, str]] = []
    has_skill = False
    for rel in expected:
        if not is_safe_rel_path(rel):
            raise CatalogError(f"不正な配布パス: {rel}")
        full = base / rel
        if full.is_symlink() or not full.is_file() or not os.access(full, os.R_OK):
            raise CatalogError(f"製品の配布物が不足しています: dist/{target_id}/{rel}")
        parts = Path(rel).parts
        if len(parts) == 3 and parts[0] == "skills" and parts[2] == "SKILL.md":
            if not SAFE_ID_RE.fullmatch(parts[1]):
                raise CatalogError(f"不正な配布パス: {rel}")
            has_skill = True
            entries.append(("skills", parts[1]))
        elif len(parts) == 2 and parts[0] == "agents":
            if not SAFE_ID_RE.fullmatch(parts[1]):
                raise CatalogError(f"不正な配布パス: {rel}")
            entries.append(("agents", parts[1]))
        elif len(parts) == 2 and parts[0] == "rules":
            if not SAFE_ID_RE.fullmatch(parts[1]):
                raise CatalogError(f"不正な配布パス: {rel}")
            entries.append(("rules", parts[1]))
        elif parts[0] != "skills":
            raise CatalogError(f"不正な配布パス: {rel}")

    if not has_skill:
        raise CatalogError(f"{target_id} の配布物に SKILL.md がありません。")
    return entries
