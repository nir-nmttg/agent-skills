"""agent-skills 専用 CLI のサブコマンド定義（Single Source of Truth）。"""
from __future__ import annotations

from pathlib import Path
from typing import NamedTuple


class CommandSpec(NamedTuple):
    name: str
    scope: str
    rel_path: str
    pass_product_env: bool
    description: str

    @property
    def script_ref(self) -> str:
        return "scripts/" + Path(self.rel_path).name

    @property
    def interpreter(self) -> str:
        suffix = Path(self.rel_path).suffix
        if suffix == ".py":
            return "python"
        if suffix == ".sh":
            return "bash"
        raise ValueError(f"未対応のスクリプト拡張子です: {self.rel_path}")


# scope: "any"（導入済み製品で実行）, "product"（省略可の製品一致確認）, "<製品ID>"（特定製品専用）
COMMANDS: tuple[CommandSpec, ...] = (
    CommandSpec(
        name="review",
        scope="any",
        # 実体はルート共用 scripts/review.py（sparse checkout 時は配布先を参照）
        rel_path="skills/review-code-changes/scripts/review.py",
        pass_product_env=True,
        description="設計（plan）・実装（changes）レビューの準備・実行・記録を行う",
    ),
    CommandSpec(
        name="configure-reviews",
        scope="any",
        rel_path="skills/configure-reviews/scripts/omni_review.py",
        pass_product_env=True,
        description="レビュー担当の設定表示・自動設定・疎通確認・保存・単体復帰を行う",
    ),
    CommandSpec(
        name="worktree",
        scope="codex",
        rel_path="skills/delegate-implementation/scripts/worktree.py",
        pass_product_env=True,
        description="実装委任用 worktree の準備・差分確認・反映・片づけを行う",
    ),
    CommandSpec(
        name="check-skills",
        scope="product",
        rel_path="skills/check-skills/scripts/check_skills.py",
        pass_product_env=True,
        description="導入済み製品のスキル導入・リンク・CLI 状態を確認する",
    ),
    CommandSpec(
        name="list-github-todos",
        scope="any",
        rel_path="skills/list-github-todos/scripts/github-todo.sh",
        pass_product_env=False,
        description="自分の GitHub Issue・PR・メンション一覧を取得する",
    ),
    CommandSpec(
        name="git-pr-state",
        scope="any",
        rel_path="skills/suggest-next-step/scripts/git-pr-state.sh",
        pass_product_env=False,
        description="現在の Git・PR 状態を読み取り専用で取得する",
    ),
    CommandSpec(
        name="update-skills",
        scope="product",
        rel_path="skills/update-skills/scripts/update.sh",
        pass_product_env=True,
        description="スキル集を更新し導入済み製品のリンクと状態を確認する",
    ),
    CommandSpec(
        name="rename-run",
        scope="any",
        rel_path="skills/rename-files/scripts/new-rename-files-run.sh",
        pass_product_env=False,
        description="rename-files 用の実行フォルダを新規作成する",
    ),
    CommandSpec(
        name="magi",
        scope="any",
        rel_path="skills/magi-planning/scripts/magi.py",
        pass_product_env=True,
        description="Fable・Carbon・Astra の3モデル並列で計画立案・相互批評・多数決を行う",
    ),
)

RETIRED_COMMANDS: dict[str, str] = {
    "switch-skills": (
        "switch-skills は複数環境同時導入への移行に伴い廃止されました。"
        "追加導入は `scripts/link-skills.sh --<製品>`、個別解除は `scripts/link-skills.sh --unlink --<製品>` を使ってください。"
    ),
}


def requires_product_flag(spec: CommandSpec) -> bool:
    """複数環境同時導入時に --product <製品> の明示が必要なサブコマンドか返す。"""
    return spec.pass_product_env and spec.scope in ("any", "product")


def command_map(commands: tuple[CommandSpec, ...] | None = None) -> dict[str, CommandSpec]:
    """サブコマンド名から CommandSpec への辞書を返す（重複時は ValueError）。"""
    specs = COMMANDS if commands is None else commands
    mapping: dict[str, CommandSpec] = {}
    for spec in specs:
        if spec.name in mapping:
            raise ValueError(f"CLI コマンド名が重複しています: {spec.name}")
        mapping[spec.name] = spec
    return mapping


def cli_commands_map(commands: tuple[CommandSpec, ...] | None = None) -> dict[str, str]:
    """scripts/<file> から `agent-skills <name>` への変換辞書を返す（重複時は ValueError）。"""
    mapping: dict[str, str] = {}
    for spec in command_map(commands).values():
        ref = spec.script_ref
        if ref in mapping:
            raise ValueError(f"CLI スクリプト参照が重複しています: {ref}")
        mapping[ref] = f"agent-skills {spec.name}"
    return mapping
