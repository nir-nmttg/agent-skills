#!/usr/bin/env python3
"""専用 CLI agent-skills、スナップショット配置、環境防御、静的検査、Python 3.9 互換の網羅テスト。"""
from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]


def run_cmd(
    *args: str | Path,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    check: bool = False,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        [str(a) for a in args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        errors="replace",
        check=False,
    )
    if check and result.returncode != 0:
        raise AssertionError(f"{args} failed ({result.returncode}):\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}")
    return result


class AgentSkillsCliIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="agent-skills-cli-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.repo = self.base / "checkout"
        self.home = self.base / "home"
        self.home.mkdir()
        self.xdg_data = self.base / "xdg-data"
        self.xdg_config = self.base / "xdg-config"
        self.bin_dir = self.base / "bin"
        self.claude_config = self.base / "claude-config"
        self.codex_home = self.base / "codex-home"
        self._copy_repo(self.repo)
        self._init_git(self.repo)

    def _copy_repo(self, dest: Path) -> None:
        dest.mkdir(parents=True, exist_ok=True)
        for folder in ("dist", "scripts"):
            shutil.copytree(
                REPO_ROOT / folder,
                dest / folder,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "tests"),
            )
        shutil.copy2(REPO_ROOT / ".agent-skills-root", dest / ".agent-skills-root")

    def _init_git(self, repo: Path) -> None:
        run_cmd("git", "init", "-q", "-b", "main", cwd=repo, check=True)
        run_cmd("git", "config", "user.name", "CLI Tests", cwd=repo, check=True)
        run_cmd("git", "config", "user.email", "cli-tests@example.invalid", cwd=repo, check=True)
        run_cmd("git", "add", "-A", cwd=repo, check=True)
        run_cmd("git", "commit", "-qm", "initial fixture", cwd=repo, check=True)

    def base_env(self, overrides: dict[str, str] | None = None) -> dict[str, str]:
        env = os.environ.copy()
        env.update(
            {
                "HOME": str(self.home),
                "XDG_DATA_HOME": str(self.xdg_data),
                "XDG_CONFIG_HOME": str(self.xdg_config),
                "AGENT_SKILLS_BIN_DIR": str(self.bin_dir),
                "CLAUDE_CONFIG_DIR": str(self.claude_config),
                "CODEX_HOME": str(self.codex_home),
                "PATH": str(self.bin_dir) + os.pathsep + os.environ.get("PATH", ""),
            }
        )
        env.pop("AGENT_SKILLS_CALLER_PATH", None)
        env.pop("AGENT_SKILLS_DEFAULT_BRANCH", None)
        env.pop("AGENT_SKILLS_LINK_LOCK", None)
        if overrides:
            for k, v in overrides.items():
                if v is None:
                    env.pop(k, None)
                else:
                    env[k] = v
        return env

    def link(
        self,
        *args: str,
        repo: Path | None = None,
        overrides: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        target_repo = repo or self.repo
        return run_cmd("bash", target_repo / "scripts/link-skills.sh", *args, env=self.base_env(overrides))

    def test_cli_dispatch_help_version_args_and_product_guards(self) -> None:
        res = self.link("--codex")
        self.assertEqual(res.returncode, 0, res.stderr)
        cli = self.bin_dir / "agent-skills"
        self.assertTrue(cli.is_symlink())
        env = self.base_env()

        help_res = run_cmd(cli, "help", env=env)
        self.assertEqual(help_res.returncode, 0, help_res.stderr)
        self.assertIn("workflow", help_res.stdout)
        self.assertIn("antigravity, codex", help_res.stdout)

        ver_res = run_cmd(cli, "version", env=env)
        self.assertEqual(ver_res.returncode, 0, ver_res.stderr)
        self.assertIn("generation: 1", ver_res.stdout)
        self.assertIn("installed_products: codex", ver_res.stdout)
        self.assertNotIn("claude-code", ver_res.stdout)

        # 未定義サブコマンド
        unknown = run_cmd(cli, "no-such-cmd", env=env)
        self.assertEqual(unknown.returncode, 2)

        # check-skills / update-skills の余剰引数・非 CLI 製品・--help 非実行・未導入製品
        self.assertEqual(run_cmd(cli, "check-skills", env=env).returncode, 2)
        self.assertEqual(run_cmd(cli, "check-skills", "codex", "extra", env=env).returncode, 2)
        self.assertEqual(run_cmd(cli, "update-skills", "codex", "extra", env=env).returncode, 2)
        self.assertEqual(run_cmd(cli, "check-skills", "claude-code", env=env).returncode, 2)
        self.assertEqual(run_cmd(cli, "update-skills", "claude-code", env=env).returncode, 2)

        upd_help = run_cmd(cli, "update-skills", "codex", "--help", env=env)
        self.assertEqual(upd_help.returncode, 0, upd_help.stderr)
        self.assertIn("使い方: agent-skills update-skills <product>", upd_help.stdout)

        # Codex 単体導入時に Antigravity 専用や未導入製品を拒否
        uninstalled_check = run_cmd(cli, "check-skills", "antigravity", env=env)
        self.assertEqual(uninstalled_check.returncode, 1)
        self.assertIn("--antigravity", uninstalled_check.stderr)
        uninstalled_upd = run_cmd(cli, "update-skills", "antigravity", env=env)
        self.assertEqual(uninstalled_upd.returncode, 1)
        self.assertIn("--antigravity", uninstalled_upd.stderr)
        uninstalled_h = run_cmd(cli, "hydrogen", "--help", env=env)
        self.assertEqual(uninstalled_h.returncode, 1)
        self.assertIn("--antigravity", uninstalled_h.stderr)

        # 全サブコマンドの CLI 経由スモーク（--help / 実入口）
        self.assertEqual(self.link("--all").returncode, 0)
        for subcmd in ("workflow", "review", "configure-reviews", "probe-reviews", "worktree", "changes", "hydrogen"):
            with self.subTest(smoke=subcmd):
                smoke = run_cmd(cli, subcmd, "--help", env=env)
                self.assertEqual(smoke.returncode, 0, f"{subcmd}: {smoke.stderr}")
        rn = run_cmd(cli, "rename-run", env=env)
        self.assertEqual(rn.returncode, 0, rn.stderr)
        self.assertTrue(Path(rn.stdout.strip()).is_dir())
        # cwd=/ および cwd=$HOME でも SAFE_PATH がシステム bin・~/.local/bin を保持すること
        root_cwd_res = run_cmd(cli, "workflow", "--help", cwd=Path("/"), env=env)
        self.assertEqual(root_cwd_res.returncode, 0, root_cwd_res.stderr)
        home_cwd_res = run_cmd(cli, "workflow", "--help", cwd=self.home, env=env)
        self.assertEqual(home_cwd_res.returncode, 0, home_cwd_res.stderr)

    def test_launcher_env_and_path_hardening_across_all_stages(self) -> None:
        res = self.link("--all")
        self.assertEqual(res.returncode, 0, res.stderr)
        cli = self.bin_dir / "agent-skills"

        # ワークスペース内偽 bin と world-writable 偽 bin、さらに symlink 経由の偽 bin
        work_dir = self.base / "workspace"
        work_dir.mkdir()
        (work_dir / ".git").mkdir()
        ws_bin = work_dir / ".venv/bin"
        ws_bin.mkdir(parents=True)
        (ws_bin / "git").write_text("#!/bin/sh\necho WS_GIT_HIJACKED >&2\nexit 99\n", encoding="utf-8")
        (ws_bin / "git").chmod(0o755)

        sym_bin = self.base / "sym-ws-bin"
        sym_bin.symlink_to(ws_bin)

        ww_bin = self.base / "world-writable-bin"
        ww_bin.mkdir()
        ww_bin.chmod(0o777)
        (ww_bin / "git").write_text("#!/bin/sh\necho WW_GIT_HIJACKED >&2\nexit 98\n", encoding="utf-8")
        (ww_bin / "git").chmod(0o755)

        pwn_marker = self.base / "pwned"
        evil_bash_env = self.base / "evil_bash_env.sh"
        evil_bash_env.write_text(f"touch {pwn_marker}\n", encoding="utf-8")
        evil_py = self.base / "evil_py"
        evil_py.mkdir()
        (evil_py / "sitecustomize.py").write_text(f"open({str(pwn_marker)!r}, 'w').write('py')\n", encoding="utf-8")

        hostile_path = os.pathsep.join([
            ".",
            str(ws_bin),
            str(sym_bin),
            str(ww_bin),
            str(self.bin_dir),
            os.environ.get("PATH", ""),
        ])
        hostile_env = self.base_env(
            {
                "PATH": hostile_path,
                "BASH_ENV": str(evil_bash_env),
                "ENV": str(evil_bash_env),
                "SHELLOPTS": "xtrace",
                "BASHOPTS": "extdebug",
                "PS4": f"$(touch {pwn_marker})+ ",
                "BASH_FUNC_git%%": f"() {{ touch {pwn_marker}; }}",
                "PYTHONPATH": str(evil_py),
                "PYTHONSTARTUP": str(evil_bash_env),
                "XDG_DATA_HOME": str(self.base / "fake-xdg"),
                "HOME": str(self.base / "fake-home"),
                "AGENT_SKILLS_CHECKOUT": str(self.base / "fake-checkout"),
            }
        )

        # Python 系（workflow --help）と Bash 系（git-pr-state / check-skills）で攻撃が一切発火しないこと
        py_res = run_cmd(cli, "workflow", "--help", cwd=work_dir, env=hostile_env)
        self.assertEqual(py_res.returncode, 0, py_res.stderr)
        self.assertFalse(pwn_marker.exists(), "環境変数攻撃が発火しました")

        sh_res = run_cmd(cli, "git-pr-state", cwd=self.repo, env=hostile_env)
        self.assertEqual(sh_res.returncode, 0, sh_res.stderr)
        self.assertNotIn("WS_GIT_HIJACKED", sh_res.stderr)
        self.assertNotIn("WW_GIT_HIJACKED", sh_res.stderr)
        self.assertFalse(pwn_marker.exists(), "Bash 系サブコマンドで環境変数攻撃が発火しました")

        # 退避された AGENT_SKILLS_CALLER_PATH により PATH 診断が元 PATH の別実体優先を検出でき、
        # 親環境からの偽 AGENT_SKILLS_CALLER_PATH 注入では誤魔化されないこと
        shadow_dir = self.base / "shadow-bin"
        shadow_dir.mkdir()
        (shadow_dir / "agent-skills").write_text("#!/bin/sh\necho shadow\n", encoding="utf-8")
        (shadow_dir / "agent-skills").chmod(0o755)
        shadow_env = self.base_env(
            {
                "PATH": str(shadow_dir) + os.pathsep + str(self.bin_dir) + os.pathsep + os.environ.get("PATH", ""),
                "AGENT_SKILLS_CALLER_PATH": str(self.bin_dir),
                "PYTHONINSPECT": "1",
            }
        )
        diag = run_cmd(cli, "check-skills", "codex", env=shadow_env)
        self.assertEqual(diag.returncode, 0, diag.stderr)
        self.assertIn("別実体優先", diag.stdout)

    def test_review_snapshot_self_contained_templates_without_checkout_skills_dir(self) -> None:
        # checkout には dist/ と scripts/ しかなく skills/ が一切存在しない（sparse checkout 相当）
        self.assertFalse((self.repo / "skills").exists())
        res = self.link("--all")
        self.assertEqual(res.returncode, 0, res.stderr)
        cli = self.bin_dir / "agent-skills"
        env = self.base_env()

        target_project = self.base / "target-project"
        target_project.mkdir()
        run_cmd("git", "init", "-q", "-b", "main", cwd=target_project, check=True)
        run_cmd("git", "config", "user.name", "Test", cwd=target_project, check=True)
        run_cmd("git", "config", "user.email", "t@example.invalid", cwd=target_project, check=True)
        (target_project / "app.py").write_text("print('v1')\n", encoding="utf-8")
        run_cmd("git", "add", "app.py", cwd=target_project, check=True)
        run_cmd("git", "commit", "-qm", "init", cwd=target_project, check=True)
        (target_project / "app.py").write_text("print('v2')\n", encoding="utf-8")

        cases = (
            ("review-plan", {"requirements.md": "R1: test\n", "design.md": "plan body\n"}, "# 設計レビュー", []),
            ("review-changes", {"requirements.md": "R1: test\n"}, "# 実装レビュー", ["--uncommitted"]),
            ("review-architecture", {"constraints.md": "C1: layer\n"}, "# 設計適合レビュー", ["--uncommitted"]),
        )
        for kind, files, expected_heading, extra_args in cases:
            with self.subTest(kind=kind):
                created = run_cmd(
                    cli, "review", "new-run", "--product", "antigravity", kind, "smoke", env=env, check=True
                )
                run_dir = Path(created.stdout.strip())
                self.assertEqual(run_dir.parent, self.repo / f"artifacts/{kind}/antigravity")
                for fname, body in files.items():
                    (run_dir / fname).write_text(body, encoding="utf-8")
                run_cmd(
                    cli, "review", "prepare", run_dir, "--cd", target_project, *extra_args, env=env, check=True
                )
                prompt = (run_dir / "prompt.md").read_text(encoding="utf-8")
                self.assertIn(expected_heading, prompt)

    def test_check_skills_does_not_execute_tampered_checkout_and_detects_digest_drift(self) -> None:
        res = self.link("--codex")
        self.assertEqual(res.returncode, 0, res.stderr)
        cli = self.bin_dir / "agent-skills"
        env = self.base_env()

        # 正常時は正常表示
        ok_out = run_cmd(cli, "check-skills", "codex", env=env, check=True).stdout
        self.assertIn("状態: ✅ 正常", ok_out)

        # checkout 側の check.sh を改変しても、スナップショットは改変コードを実行せず世代乖離のみ検出
        checkout_check = self.repo / "dist/codex/skills/check-skills/scripts/check.sh"
        checkout_check.write_text(checkout_check.read_text(encoding="utf-8") + "\necho TAMPERED_CHECK_RAN\n", encoding="utf-8")

        drift_out = run_cmd(cli, "check-skills", "codex", env=env, check=True).stdout
        self.assertNotIn("TAMPERED_CHECK_RAN", drift_out)
        self.assertIn("世代乖離", drift_out)

        # スナップショット側の実ファイル自体が破損した場合も検知できること
        snap_skill = self.xdg_data / "agent-skills/runtime/current/dist/codex/skills/list-github-todos/SKILL.md"
        snap_skill.write_text("corrupted snapshot\n", encoding="utf-8")
        corrupt_out = run_cmd(cli, "check-skills", "codex", env=env, check=True).stdout
        self.assertIn("スナップショット破損", corrupt_out)

        # bin/dispatch.py 欠損や config.json の非信頼パスを直接診断で検出し、任意バイナリを実行しないこと
        cur_dir = (self.xdg_data / "agent-skills/runtime/current").resolve()
        (cur_dir / "bin/dispatch.py").unlink()
        evil_marker = self.base / "evil_probe_ran"
        evil_bin = self.base / "evil-python"
        evil_bin.write_text(f"#!/bin/sh\ntouch {evil_marker}\nexit 0\n", encoding="utf-8")
        evil_bin.chmod(0o755)
        cfg_file = cur_dir / "bin/config.json"
        cfg_data = json.loads(cfg_file.read_text(encoding="utf-8"))
        cfg_data["python_bin"] = str(evil_bin)
        cfg_file.write_text(json.dumps(cfg_data), encoding="utf-8")
        broken_diag = run_cmd(
            "bash",
            self.repo / "dist/codex/skills/check-skills/scripts/check.sh",
            env=env,
            check=True,
        ).stdout
        self.assertIn("bin/dispatch.py", broken_diag)
        self.assertIn("信頼済みディレクトリ外", broken_diag)
        self.assertFalse(evil_marker.exists(), "非信頼ディレクトリ内の実行ファイルが診断で起動されました")

        # 直接フォールバック実行で未配置・PATH 外を診断できること
        no_cli_env = self.base_env(
            {
                "AGENT_SKILLS_BIN_DIR": str(self.base / "empty-bin"),
                "XDG_DATA_HOME": str(self.base / "empty-xdg"),
                "PATH": "/usr/bin:/bin:/opt/homebrew/bin:/usr/local/bin",
            }
        )
        direct_out = run_cmd(
            "bash",
            self.repo / "dist/codex/skills/check-skills/scripts/check.sh",
            env=no_cli_env,
            check=True,
        ).stdout
        self.assertIn("未配置", direct_out)
        self.assertIn("`PATH` 外", direct_out)

    def test_generation_retention_conflict_ownership_takeover_and_dirty_policy(self) -> None:
        # 1. 他者管理バイナリ衝突時はスキルリンク変更前に終了コード 1 で停止
        self.bin_dir.mkdir(parents=True)
        foreign_bin = self.bin_dir / "agent-skills"
        foreign_bin.write_text("#!/bin/sh\necho foreign\n", encoding="utf-8")
        foreign_bin.chmod(0o755)
        blocked = self.link("--antigravity")
        self.assertEqual(blocked.returncode, 1)
        self.assertFalse((self.home / ".gemini/config/skills").exists())
        self.assertEqual(foreign_bin.read_text(encoding="utf-8"), "#!/bin/sh\necho foreign\n")
        foreign_bin.unlink()

        # 2. D1: dirty・非既定ブランチは既定拒否、--allow-dirty で許可、--claude 単体は HOME 未設定・dirty でも許可
        (self.repo / "scripts/untracked_probe.txt").write_text("dirty\n", encoding="utf-8")
        dirty_denied = self.link("--codex")
        self.assertEqual(dirty_denied.returncode, 1)
        self.assertIn("--allow-dirty", dirty_denied.stderr)
        self.assertFalse((self.home / ".agents/skills").exists())

        claude_ok = self.link("--claude", overrides={"HOME": None, "XDG_DATA_HOME": None, "AGENT_SKILLS_BIN_DIR": None})
        self.assertEqual(claude_ok.returncode, 0, claude_ok.stderr)
        self.assertFalse((self.bin_dir / "agent-skills").exists())

        dirty_allowed = self.link("--codex", "--allow-dirty")
        self.assertEqual(dirty_allowed.returncode, 0, dirty_allowed.stderr)
        self.assertIn("警告（--allow-dirty）", dirty_allowed.stderr)
        (self.repo / "scripts/untracked_probe.txt").unlink()

        run_cmd("git", "checkout", "-qb", "feature-test", cwd=self.repo, check=True)
        branch_denied = self.link("--antigravity")
        self.assertEqual(branch_denied.returncode, 1)
        self.assertIn("既定ブランチ", branch_denied.stderr)
        run_cmd("git", "checkout", "-q", "main", cwd=self.repo, check=True)

        # 3. 世代保持（current + 直前 1 世代のみ保持、2 世代前と非生存ステージ削除、無関係な g* は保護）＆部分リンクマージ
        runtime_root = self.xdg_data / "agent-skills/runtime"
        stale_stage = runtime_root / ".stage.999999.deadbeef"
        stale_stage.mkdir(parents=True)
        unrelated_g = runtime_root / "g-unrelated-user-dir"
        unrelated_g.mkdir(parents=True)
        (unrelated_g / "keep.txt").write_text("keep\n", encoding="utf-8")
        self.assertEqual(self.link("--antigravity").returncode, 0)  # gen 2 (codex + antigravity merged)
        self.assertEqual(self.link("--codex").returncode, 0)        # gen 3 (latest = codex or antigravity)
        self.assertFalse(stale_stage.exists())
        self.assertTrue((unrelated_g / "keep.txt").is_file(), "無関係な g* ディレクトリが誤削除されました")
        gen_dirs = sorted(p.name for p in runtime_root.iterdir() if p.is_dir() and p.name.startswith("g0"))
        self.assertEqual(len(gen_dirs), 2, f"current + 直前1世代のみ残るべき: {gen_dirs}")
        cfg = json.loads((runtime_root / "current/bin/config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["installed_products"], ["antigravity", "codex"])
        # 両製品とも checkout に揃っているため同世代へマージされ ID 昇順で決定的選択される
        self.assertEqual(cfg["latest_product"], "antigravity")
        self.assertNotIn("claude-code", cfg["installed_products"])

        # 同一 checkout への --takeover-runtime 再指定では既導入製品が消えないこと
        same_takeover = self.link("--codex", "--takeover-runtime")
        self.assertEqual(same_takeover.returncode, 0, same_takeover.stderr)
        cfg_same = json.loads((runtime_root / "current/bin/config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg_same["installed_products"], ["antigravity", "codex"])

        # sparse checkout 相当で dist/antigravity を外した状態で --codex を更新すると
        # antigravity は旧世代を維持し、latest_product はより新しい世代の codex になる
        run_cmd("git", "sparse-checkout", "init", "--cone", cwd=self.repo, check=True)
        run_cmd("git", "sparse-checkout", "set", "scripts", "dist/codex", cwd=self.repo, check=True)
        self.assertEqual(self.link("--codex").returncode, 0)
        cfg_sparse = json.loads((runtime_root / "current/bin/config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg_sparse["installed_products"], ["antigravity", "codex"])
        self.assertEqual(cfg_sparse["latest_product"], "codex")

        # 旧スナップショットが破損した状態で引き継ごうとすると拒否されること
        snap_ag = runtime_root / "current/dist/antigravity/skills/list-github-todos/SKILL.md"
        snap_ag.write_text("tampered\n", encoding="utf-8")
        corrupt_carry = self.link("--codex")
        self.assertEqual(corrupt_carry.returncode, 1)
        self.assertIn("破損", corrupt_carry.stderr)
        run_cmd("git", "sparse-checkout", "disable", cwd=self.repo, check=True)
        # 正常な --all で復旧して以降のテストへ進む
        self.assertEqual(self.link("--all").returncode, 0)

        # 4. 別 checkout 保護（存続中は --takeover-runtime でも拒否）と移動後の分割 --takeover-runtime 復旧
        repo2 = self.base / "checkout-moved"
        self._copy_repo(repo2)
        self._init_git(repo2)
        alive_refused = self.link("--all", "--takeover-runtime", repo=repo2)
        self.assertEqual(alive_refused.returncode, 1)
        self.assertIn("現在も存在します", alive_refused.stderr)

        shutil.rmtree(self.repo)
        missing_refused = self.link("--all", repo=repo2)
        self.assertEqual(missing_refused.returncode, 1)
        self.assertIn("--takeover-runtime", missing_refused.stderr)

        # 分割実行: 先に --antigravity --takeover-runtime → 続けて --codex と --claude でも壊れたリンクが貼り替わる
        t1 = self.link("--antigravity", "--takeover-runtime", repo=repo2)
        self.assertEqual(t1.returncode, 0, t1.stderr)
        self.assertIn("relinked  check-skills", t1.stdout)
        cfg_t1 = json.loads((runtime_root / "current/bin/config.json").read_text(encoding="utf-8"))
        # takeover 時は旧 checkout 由来の codex を引き継がない
        self.assertEqual(cfg_t1["installed_products"], ["antigravity"])

        t2 = self.link("--codex", repo=repo2)
        self.assertEqual(t2.returncode, 0, t2.stderr)
        self.assertIn("relinked  check-skills", t2.stdout)
        self.assertEqual(
            os.readlink(self.home / ".agents/skills/check-skills"),
            str((repo2 / "dist/codex/skills/check-skills").resolve()),
        )

        t3 = self.link("--claude", repo=repo2)
        self.assertEqual(t3.returncode, 0, t3.stderr)
        self.assertIn("relinked  check-skills", t3.stdout)
        self.assertEqual(
            os.readlink(self.claude_config / "skills/check-skills"),
            str((repo2 / "dist/claude-code/skills/check-skills").resolve()),
        )

    def test_archive_distribution_and_legacy_updater_upgrade_path(self) -> None:
        # 非 Git アーカイブ配布
        archive = self.base / "archive-release"
        self._copy_repo(archive)
        self.assertFalse((archive / ".git").exists())
        arch_res = self.link("--antigravity", repo=archive)
        self.assertEqual(arch_res.returncode, 0, arch_res.stderr)
        ver = run_cmd(self.bin_dir / "agent-skills", "version", env=self.base_env(), check=True).stdout
        self.assertIn("commit: archive", ver)

        # 新しい環境に切り替えて旧版 update-skills.sh のロック引き継ぎ＆オンライン既定ブランチ連携を通し確認
        self.xdg_data = self.base / "xdg-data-up"
        self.bin_dir = self.base / "bin-up"
        remote = self.base / "origin.git"
        run_cmd("git", "clone", "--bare", str(self.repo), str(remote), check=True)
        run_cmd("git", "remote", "add", "origin", str(remote), cwd=self.repo, check=True)
        # グローバル init.defaultBranch が master でも main ブランチで誤拒否されないことも併せて確認
        fake_bin = self.base / "fake-tools"
        fake_bin.mkdir()
        (fake_bin / "agy").write_text('#!/bin/sh\nif [ "$1" = --version ]; then echo "agy 1.5.13"; else echo "stub"; fi\n', encoding="utf-8")
        (fake_bin / "agy").chmod(0o755)
        up = run_cmd(
            "bash",
            self.repo / "scripts/update-skills.sh",
            "--all",
            cwd=self.repo,
            env=self.base_env(
                {
                    "PATH": str(fake_bin) + os.pathsep + str(self.bin_dir) + os.pathsep + os.environ.get("PATH", ""),
                    "GIT_CONFIG_COUNT": "1",
                    "GIT_CONFIG_KEY_0": "init.defaultBranch",
                    "GIT_CONFIG_VALUE_0": "master",
                }
            ),
        )
        self.assertEqual(up.returncode, 0, up.stdout + up.stderr)
        self.assertTrue((self.bin_dir / "agent-skills").is_symlink())

        # CLI 経由の agent-skills update-skills codex で実際に新コミットを取り込んだ直後の診断が
        # 世代乖離を誤報せず正常になること（Neon #1 / Opus #1 回帰テスト）
        pusher = self.base / "pusher"
        run_cmd("git", "clone", "-q", str(remote), str(pusher), check=True)
        run_cmd("git", "config", "user.name", "Pusher", cwd=pusher, check=True)
        run_cmd("git", "config", "user.email", "pusher@example.invalid", cwd=pusher, check=True)
        codex_doc = pusher / "dist/codex/skills/list-github-todos/SKILL.md"
        codex_doc.write_text(codex_doc.read_text(encoding="utf-8") + "\n<!-- update test -->\n", encoding="utf-8")
        run_cmd("git", "add", "dist/codex/skills/list-github-todos/SKILL.md", cwd=pusher, check=True)
        run_cmd("git", "commit", "-qm", "update codex skill", cwd=pusher, check=True)
        run_cmd("git", "push", "-q", "origin", "main", cwd=pusher, check=True)

        cli_up = run_cmd(
            self.bin_dir / "agent-skills",
            "update-skills",
            "codex",
            env=self.base_env(),
        )
        self.assertEqual(cli_up.returncode, 0, cli_up.stdout + cli_up.stderr)
        self.assertIn("状態: ✅ 正常", cli_up.stdout)
        self.assertNotIn("世代乖離", cli_up.stdout)

        # 既存 non-cone sparse checkout で dist/cli-targets.txt 未展開のとき --claude 単体は通り --codex は案内付きで止まること
        sparse_repo = self.base / "sparse-noncone"
        run_cmd("git", "clone", "-q", str(remote), str(sparse_repo), check=True)
        run_cmd(
            "git",
            "sparse-checkout",
            "set",
            "--no-cone",
            "/.agent-skills-root",
            "/scripts/",
            "/dist/targets.tsv",
            "/dist/claude-code/",
            "/dist/codex/",
            cwd=sparse_repo,
            check=True,
        )
        self.assertFalse((sparse_repo / "dist/cli-targets.txt").exists())
        sparse_claude = self.link("--claude", repo=sparse_repo)
        self.assertEqual(sparse_claude.returncode, 0, sparse_claude.stderr)
        sparse_codex = self.link("--codex", repo=sparse_repo)
        self.assertEqual(sparse_codex.returncode, 1)
        self.assertIn("sparse-checkout add", sparse_codex.stderr)


class BuildChecksAndPython39CompatibilityTests(unittest.TestCase):
    def test_build_static_checks_for_cli_syntax_direct_refs_and_parity(self) -> None:
        with tempfile.TemporaryDirectory(prefix="cli-build-checks-") as tmp:
            repo = Path(tmp).resolve() / "repo"
            for folder in ("skills", "targets", "scripts", "references", "rules"):
                shutil.copytree(REPO_ROOT / folder, repo / folder, ignore=shutil.ignore_patterns("__pycache__", "tests"))
            shutil.copy2(REPO_ROOT / ".agent-skills-root", repo / ".agent-skills-root")
            build = [sys.executable, "-B", str(repo / "scripts/build-skills.py")]
            run_cmd(*build, "--write", check=True)
            self.assertEqual((repo / "dist/cli-targets.txt").read_text(encoding="utf-8"), "antigravity\ncodex\n")

            # 1. 予約別名 allow-dirty / takeover-runtime の拒否
            codex_toml = repo / "targets/codex/target.toml"
            orig_toml = codex_toml.read_text(encoding="utf-8")
            for reserved in ("allow-dirty", "takeover-runtime"):
                codex_toml.write_text(orig_toml.replace('alias = "codex"', f'alias = "{reserved}"'), encoding="utf-8")
                bad = run_cmd(*build, "--check")
                self.assertNotEqual(bad.returncode, 0, reserved)
            codex_toml.write_text(orig_toml, encoding="utf-8")

            # 2. 禁止構文（&&, |, >, $VAR, $(...), バッククォート, {a,b}, 末尾 &, ラッパー, 継続行 2 行目 $VAR）
            exec_md = repo / "targets/antigravity/skills/list-github-todos/execution.md"
            orig_exec = exec_md.read_text(encoding="utf-8")
            bad_snippets = (
                "agent-skills list-github-todos && echo hi",
                "agent-skills list-github-todos | cat",
                "agent-skills list-github-todos > out.txt",
                "agent-skills list-github-todos $HOME",
                "agent-skills list-github-todos $(pwd)",
                "agent-skills list-github-todos `pwd`",
                "agent-skills list-github-todos {a,b}",
                "agent-skills list-github-todos &",
                "FOO=1 agent-skills list-github-todos",
                "env agent-skills list-github-todos",
                "timeout 10 agent-skills list-github-todos",
                "agent-skills list-github-todos \\\n  $HOME",
            )
            for snippet in bad_snippets:
                exec_md.write_text(f"## Antigravity での実行\n\n```bash\n{snippet}\n```\n", encoding="utf-8")
                res = run_cmd(*build, "--check")
                self.assertNotEqual(res.returncode, 0, f"should reject: {snippet}")

            # 3. ホスト直接参照の残存禁止
            exec_md.write_text("## Antigravity での実行\n\n```bash\nbash scripts/github-todo.sh\n```\n", encoding="utf-8")
            direct_bad = run_cmd(*build, "--check")
            self.assertNotEqual(direct_bad.returncode, 0)
            self.assertIn("ホストスクリプト直接参照", direct_bad.stderr)
            exec_md.write_text(orig_exec, encoding="utf-8")

            # 4. CLI 製品間バイト一致検査（片方だけ共通スクリプトを変更すると --check が失敗する）
            wf_codex = repo / "dist/codex/skills/refactor-codebase/scripts/workflow.py"
            wf_orig = wf_codex.read_text(encoding="utf-8")
            wf_codex.write_text(wf_orig + "\n# drift\n", encoding="utf-8")
            parity_bad = run_cmd(*build, "--check", "--target", "antigravity")
            self.assertNotEqual(parity_bad.returncode, 0)
            self.assertIn("一致しません", parity_bad.stderr)
            wf_codex.write_text(wf_orig, encoding="utf-8")
            run_cmd(*build, "--check", check=True)

    def test_runtime_python_files_are_python39_compatible(self) -> None:
        py_files: list[Path] = []
        for pattern in ("scripts/*.py", "skills/*/scripts/*.py", "targets/*/scripts/*.py"):
            for path in sorted(REPO_ROOT.glob(pattern)):
                if path.name == "build-skills.py":
                    continue
                py_files.append(path)
        self.assertGreater(len(py_files), 0)

        for path in py_files:
            with self.subTest(path=str(path.relative_to(REPO_ROOT))):
                source = path.read_text(encoding="utf-8")
                tree = ast.parse(source, filename=str(path), feature_version=(3, 9))
                has_future_annotations = any(
                    isinstance(node, ast.ImportFrom)
                    and node.module == "__future__"
                    and any(alias.name == "annotations" for alias in node.names)
                    for node in tree.body
                )
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import) and any(a.name == "tomllib" for a in node.names):
                        self.fail(f"{path}: Python 3.9 で使えない tomllib を import しています")
                    if isinstance(node, ast.ImportFrom) and node.module == "tomllib":
                        self.fail(f"{path}: Python 3.9 で使えない tomllib を import しています")
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                        if node.func.id in ("isinstance", "issubclass") and len(node.args) >= 2:
                            if any(isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.BitOr) for sub in ast.walk(node.args[1])):
                                self.fail(f"{path}:{node.lineno}: Python 3.9 非互換の union 型 {node.func.id} が使われています")
                        if node.func.id == "zip" and any(kw.arg == "strict" for kw in node.keywords):
                            self.fail(f"{path}:{node.lineno}: Python 3.9 非互換の zip(..., strict=...) が使われています")
                    if not has_future_annotations and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        ann_nodes = [a.annotation for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs if a.annotation]
                        if node.args.vararg and node.args.vararg.annotation:
                            ann_nodes.append(node.args.vararg.annotation)
                        if node.args.kwarg and node.args.kwarg.annotation:
                            ann_nodes.append(node.args.kwarg.annotation)
                        if node.returns:
                            ann_nodes.append(node.returns)
                        for ann in ann_nodes:
                            if any(isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.BitOr) for sub in ast.walk(ann)):
                                self.fail(f"{path}:{node.lineno}: __future__ annotations なしで X | Y 注釈が使われています")

    def test_safe_exec_dir_contract_matches_across_four_implementations(self) -> None:
        import importlib.util

        def load(name: str, rel: str):
            spec = importlib.util.spec_from_file_location(name, REPO_ROOT / rel)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod

        dispatch_mod = load("ag_dispatch_check", "scripts/agent-skills-dispatch.py")
        runtime_mod = load("ag_runtime_check", "scripts/runtime-install.py")
        providers_mod = load("ag_providers_check", "scripts/review_providers.py")
        hydrogen_mod = load("ag_hydrogen_check", "targets/antigravity/scripts/run_hydrogen.py")

        with tempfile.TemporaryDirectory(prefix="safe-dir-parity-") as tmp:
            base = Path(tmp).resolve()
            safe_dir = base / "safe-bin"
            safe_dir.mkdir(mode=0o755)
            ww_dir = base / "world-writable"
            ww_dir.mkdir()
            ww_dir.chmod(0o777)
            ws_dir = base / "repo"
            ws_dir.mkdir()
            (ws_dir / ".git").mkdir()
            ws_sub = ws_dir / "nested/bin"
            ws_sub.mkdir(parents=True)
            sym_to_ws = base / "sym-ws"
            sym_to_ws.symlink_to(ws_sub)

            old_cwd = Path.cwd()
            try:
                os.chdir(ws_dir)
                forbidden = runtime_mod.forbidden_workspace_roots()
                euid = os.geteuid()
                for cand, expected in (
                    (safe_dir, True),
                    (ww_dir, False),
                    (ws_sub, False),
                    (sym_to_ws, False),
                    (base / "missing", False),
                ):
                    with self.subTest(candidate=cand.name):
                        r_dispatch = dispatch_mod.is_safe_path_dir(str(cand), forbidden, euid)
                        r_runtime = runtime_mod.is_safe_exec_dir(str(cand), check_workspace=True)
                        r_providers = providers_mod._is_safe_fallback_dir(cand)
                        r_hydrogen = hydrogen_mod._is_safe_fallback_dir(cand)
                        self.assertEqual((r_dispatch, r_runtime, r_providers, r_hydrogen), (expected,) * 4)

                # cwd=/ および cwd=$HOME での build_safe_path の要素保持・順序維持を直接検証
                os.chdir(Path("/"))
                root_safe = dispatch_mod.build_safe_path("/usr/bin:/bin", "/usr/bin/python3", "/bin/bash").split(os.pathsep)
                self.assertIn("/usr/bin", root_safe)
                self.assertIn("/bin", root_safe)

                # 呼び出し元の優先順（safe_dir > /usr/bin）を保つこと
                ordered_safe = dispatch_mod.build_safe_path(
                    f"{safe_dir}{os.pathsep}/usr/bin{os.pathsep}/bin",
                    "/usr/bin/python3",
                    "/bin/bash",
                ).split(os.pathsep)
                self.assertIn(str(safe_dir), ordered_safe)
                self.assertIn("/usr/bin", ordered_safe)
                self.assertLess(ordered_safe.index(str(safe_dir)), ordered_safe.index("/usr/bin"))

                # cwd=$HOME（および ~/.git 存在時）でも $HOME 配下の安全なディレクトリが誤除外されないこと
                old_home = os.environ.get("HOME")
                fake_home = base / "fake-home"
                fake_home_bin = fake_home / ".local/bin"
                fake_home_bin.mkdir(parents=True)
                (fake_home / ".git").mkdir()
                try:
                    os.environ["HOME"] = str(fake_home)
                    os.chdir(fake_home)
                    home_safe = dispatch_mod.build_safe_path(
                        f"{fake_home_bin}{os.pathsep}/usr/bin{os.pathsep}/bin",
                        "/usr/bin/python3",
                        "/bin/bash",
                    ).split(os.pathsep)
                    self.assertIn(str(fake_home_bin), home_safe)
                finally:
                    if old_home is None:
                        os.environ.pop("HOME", None)
                    else:
                        os.environ["HOME"] = old_home
            finally:
                os.chdir(old_cwd)

    def test_shell_scripts_avoid_bash32_utf8_adjacent_var_expansion(self) -> None:
        import re

        hazard = re.compile(r"\$[A-Za-z_][A-Za-z0-9_]*[^\x00-\x7f]")
        for pattern in ("scripts/*.sh", "skills/*/scripts/*.sh", "targets/*/skills/*/scripts/*.sh"):
            for path in sorted(REPO_ROOT.glob(pattern)):
                for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                    match = hazard.search(line)
                    self.assertIsNone(
                        match,
                        f"{path.relative_to(REPO_ROOT)}:{lineno}: Bash 3.2 で UTF-8 直前の変数展開 {match.group(0) if match else ''} は ${{var}} を使ってください",
                    )


if __name__ == "__main__":
    unittest.main()
