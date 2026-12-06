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
        self.stub_bin = self.base / "stub-bin"
        self.stub_bin.mkdir()
        for cli_name in ("claude", "codex", "agy"):
            stub = self.stub_bin / cli_name
            stub.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
            stub.chmod(0o755)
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
                "PATH": str(self.bin_dir) + os.pathsep + str(self.stub_bin) + os.pathsep + os.environ.get("PATH", ""),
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
        self.assertIn("installed_product: codex", ver_res.stdout)
        self.assertNotIn("claude-code", ver_res.stdout)

        # 未定義サブコマンド
        unknown = run_cmd(cli, "no-such-cmd", env=env)
        self.assertEqual(unknown.returncode, 2)

        # check-skills は引数省略で導入済み製品を診断でき、余剰引数・非 CLI 製品・--help 非実行・未導入製品を正しく処理する
        self.assertEqual(run_cmd(cli, "check-skills", env=env).returncode, 0)
        self.assertEqual(run_cmd(cli, "check-skills", "codex", "extra", env=env).returncode, 2)
        self.assertEqual(run_cmd(cli, "update-skills", "codex", "extra", env=env).returncode, 2)
        self.assertEqual(run_cmd(cli, "check-skills", "claude-code", env=env).returncode, 2)
        self.assertEqual(run_cmd(cli, "update-skills", "claude-code", env=env).returncode, 2)

        upd_help = run_cmd(cli, "update-skills", "codex", "--help", env=env)
        self.assertEqual(upd_help.returncode, 0, upd_help.stderr)
        self.assertIn("使い方: agent-skills update-skills [product]", upd_help.stdout)

        # Codex 単体導入時に未導入製品を拒否、Codex 専用 worktree は利用可能
        self.assertEqual(run_cmd(cli, "worktree", "--help", env=env).returncode, 0)
        uninstalled_check = run_cmd(cli, "check-skills", "antigravity", env=env)
        self.assertEqual(uninstalled_check.returncode, 1)
        self.assertIn("--antigravity", uninstalled_check.stderr)
        uninstalled_upd = run_cmd(cli, "update-skills", "antigravity", env=env)
        self.assertEqual(uninstalled_upd.returncode, 1)
        self.assertIn("--antigravity", uninstalled_upd.stderr)

        # Antigravity 切替後: check-skills と共通サブコマンドのスモーク、および Codex 専用 worktree の拒否
        self.assertEqual(self.link("--antigravity").returncode, 0)
        self.assertEqual(run_cmd(cli, "check-skills", env=env).returncode, 0)
        ag_worktree = run_cmd(cli, "worktree", "--help", env=env)
        self.assertEqual(ag_worktree.returncode, 1)
        self.assertIn("--codex", ag_worktree.stderr)
        for subcmd in ("workflow", "review", "configure-reviews", "changes"):
            with self.subTest(smoke=subcmd):
                smoke = run_cmd(cli, subcmd, "--help", env=env)
                self.assertEqual(smoke.returncode, 0, f"{subcmd}: {smoke.stderr}")
        rn = run_cmd(cli, "rename-run", env=env)
        self.assertEqual(rn.returncode, 0, rn.stderr)
        self.assertTrue(Path(rn.stdout.strip()).is_dir())
        # スナップショット経由の configure-reviews auto は製品省略（AGENT_SKILLS_PRODUCT 自動補完）で保存する
        (self.stub_bin / "claude").write_text("#!/bin/sh\n[ \"$1\" = auth ] && [ \"$2\" = status ]\n", encoding="utf-8")
        (self.stub_bin / "claude").chmod(0o755)
        auto_res = run_cmd(cli, "configure-reviews", "auto", env=env)
        self.assertEqual(auto_res.returncode, 0, auto_res.stderr)
        self.assertEqual(json.loads(auto_res.stdout), {"version": 1, "plan": ["carbon", "fable"], "diff": ["carbon", "opus"]})
        (self.stub_bin / "claude").write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        (self.stub_bin / "claude").chmod(0o755)
        # cwd=/ および cwd=$HOME でも SAFE_PATH がシステム bin・~/.local/bin を保持すること
        root_cwd_res = run_cmd(cli, "workflow", "--help", cwd=Path("/"), env=env)
        self.assertEqual(root_cwd_res.returncode, 0, root_cwd_res.stderr)
        home_cwd_res = run_cmd(cli, "workflow", "--help", cwd=self.home, env=env)
        self.assertEqual(home_cwd_res.returncode, 0, home_cwd_res.stderr)

    def test_launcher_env_and_path_hardening_across_all_stages(self) -> None:
        res = self.link("--codex")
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
        res = self.link("--antigravity")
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

        # 正常時は正常表示（引数省略も可）
        ok_out = run_cmd(cli, "check-skills", env=env, check=True).stdout
        self.assertIn("状態: ✅ 正常", ok_out)

        # checkout 側の check_skills.py を改変しても、スナップショットは改変コードを実行せず世代乖離のみ検出
        checkout_check = self.repo / "dist/codex/skills/check-skills/scripts/check_skills.py"
        checkout_check.write_text(checkout_check.read_text(encoding="utf-8") + "\nprint('TAMPERED_CHECK_RAN')\n", encoding="utf-8")

        drift_out = run_cmd(cli, "check-skills", "codex", env=env, check=True).stdout
        self.assertNotIn("TAMPERED_CHECK_RAN", drift_out)
        self.assertIn("世代乖離", drift_out)

        # スナップショット側の実ファイル自体が破損した場合も検知できること
        snap_skill = self.xdg_data / "agent-skills/runtime/current/dist/codex/skills/list-github-todos/SKILL.md"
        snap_skill.write_text("corrupted snapshot\n", encoding="utf-8")
        corrupt_out = run_cmd(cli, "check-skills", env=env, check=True).stdout
        self.assertIn("スナップショット破損", corrupt_out)

        # bin/dispatch.py 欠損や config.json の非信頼パス・旧スキーマを直接診断で検出し、任意バイナリを実行しないこと
        cur_dir = (self.xdg_data / "agent-skills/runtime/current").resolve()
        (cur_dir / "bin/dispatch.py").unlink()
        evil_marker = self.base / "evil_probe_ran"
        evil_bin = self.base / "evil-python"
        evil_bin.write_text(f"#!/bin/sh\ntouch {evil_marker}\nexit 0\n", encoding="utf-8")
        evil_bin.chmod(0o755)
        cfg_file = cur_dir / "bin/config.json"
        cfg_data = json.loads(cfg_file.read_text(encoding="utf-8"))
        cfg_data["python_bin"] = str(evil_bin)
        cfg_data.pop("installed_product", None)
        cfg_data["installed_products"] = ["codex"]
        cfg_data["latest_product"] = "codex"
        cfg_file.write_text(json.dumps(cfg_data), encoding="utf-8")
        broken_diag = run_cmd(
            sys.executable, "-I", "-S", "-B",
            self.repo / "dist/codex/skills/check-skills/scripts/check_skills.py",
            env=env,
            check=True,
        ).stdout
        self.assertIn("bin/dispatch.py", broken_diag)
        self.assertIn("信頼済みディレクトリ外", broken_diag)
        self.assertIn("旧形式のランタイム設定", broken_diag)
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
            sys.executable, "-I", "-S", "-B",
            self.repo / "dist/codex/skills/check-skills/scripts/check_skills.py",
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

        # 3. 世代保持（current + 直前 1 世代のみ保持、2 世代前と非生存ステージ削除、無関係な g* は保護）＆単一製品切替
        runtime_root = self.xdg_data / "agent-skills/runtime"
        stale_stage = runtime_root / ".stage.999999.deadbeef"
        stale_stage.mkdir(parents=True)
        unrelated_g = runtime_root / "g-unrelated-user-dir"
        unrelated_g.mkdir(parents=True)
        (unrelated_g / "keep.txt").write_text("keep\n", encoding="utf-8")
        self.assertEqual(self.link("--antigravity").returncode, 0)
        cfg_ag = json.loads((runtime_root / "current/bin/config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg_ag["installed_product"], "antigravity")

        self.assertEqual(self.link("--codex").returncode, 0)
        self.assertFalse(stale_stage.exists())
        self.assertTrue((unrelated_g / "keep.txt").is_file(), "無関係な g* ディレクトリが誤削除されました")
        gen_dirs = sorted(p.name for p in runtime_root.iterdir() if p.is_dir() and p.name.startswith("g0"))
        self.assertEqual(len(gen_dirs), 2, f"current + 直前1世代のみ残るべき: {gen_dirs}")
        cfg = json.loads((runtime_root / "current/bin/config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["installed_product"], "codex")
        self.assertNotEqual(cfg["installed_product"], "claude-code")
        self.assertFalse((self.home / ".gemini/config/skills/check-skills").exists())

        # 同一 checkout への --takeover-runtime 再指定でも単一製品構成を維持すること
        same_takeover = self.link("--codex", "--takeover-runtime")
        self.assertEqual(same_takeover.returncode, 0, same_takeover.stderr)
        cfg_same = json.loads((runtime_root / "current/bin/config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg_same["installed_product"], "codex")

        # 4. 別 checkout 保護（存続中は --takeover-runtime でも拒否）と移動後の --takeover-runtime による貼り替え・他製品旧リンク解除
        repo2 = self.base / "checkout-moved"
        self._copy_repo(repo2)
        self._init_git(repo2)
        alive_refused = self.link("--antigravity", "--takeover-runtime", repo=repo2)
        self.assertEqual(alive_refused.returncode, 1)
        self.assertIn("現在も存在します", alive_refused.stderr)
        self.assertIn("--antigravity --takeover-runtime", alive_refused.stderr)

        # 旧 checkout のリンクを codex に向け、壊れた antigravity/claude リンクも用意してから旧 checkout を削除する
        (self.home / ".gemini/config/skills").mkdir(parents=True, exist_ok=True)
        (self.home / ".gemini/config/skills/check-skills").symlink_to(self.repo / "dist/antigravity/skills/check-skills")
        (self.claude_config / "skills").mkdir(parents=True, exist_ok=True)
        (self.claude_config / "skills/check-skills").symlink_to(self.repo / "dist/claude-code/skills/check-skills")
        shutil.rmtree(self.repo)
        missing_refused = self.link("--antigravity", repo=repo2)
        self.assertEqual(missing_refused.returncode, 1)
        self.assertIn("--antigravity --takeover-runtime", missing_refused.stderr)

        t1 = self.link("--antigravity", "--takeover-runtime", repo=repo2)
        self.assertEqual(t1.returncode, 0, t1.stderr)
        self.assertIn("relinked  check-skills", t1.stdout)
        self.assertIn("unlinked  check-skills", t1.stdout)
        self.assertFalse((self.home / ".agents/skills/check-skills").is_symlink())
        self.assertFalse((self.claude_config / "skills/check-skills").is_symlink())
        cfg_t1 = json.loads((runtime_root / "current/bin/config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg_t1["installed_product"], "antigravity")

        t2 = self.link("--codex", repo=repo2)
        self.assertEqual(t2.returncode, 0, t2.stderr)
        self.assertEqual(
            os.readlink(self.home / ".agents/skills/check-skills"),
            str((repo2 / "dist/codex/skills/check-skills").resolve()),
        )
        self.assertFalse((self.home / ".gemini/config/skills/check-skills").is_symlink())

        t3 = self.link("--claude", repo=repo2)
        self.assertEqual(t3.returncode, 0, t3.stderr)
        self.assertFalse((self.home / ".agents/skills/check-skills").is_symlink())
        self.assertFalse((self.bin_dir / "agent-skills").exists())
        self.assertEqual(
            os.readlink(self.claude_config / "skills/check-skills"),
            str((repo2 / "dist/claude-code/skills/check-skills").resolve()),
        )

    def test_claude_switch_deactivates_self_managed_cli_and_protects_other_owners(self) -> None:
        runtime_root = self.xdg_data / "agent-skills/runtime"
        entry_link = self.bin_dir / "agent-skills"

        # 1. 未導入時は runtime_root ディレクトリや .runtime.lock を作らない
        self.assertEqual(self.link("--claude").returncode, 0)
        self.assertFalse(runtime_root.exists())
        self.assertFalse(entry_link.exists())

        # 2. --codex → --claude 切替で自管理 CLI 入口と世代を解除し、.runtime.lock / runtime_root は残す
        self.assertEqual(self.link("--codex").returncode, 0)
        self.assertTrue(entry_link.is_symlink())
        self.assertTrue((runtime_root / "current").is_symlink())

        deact = self.link("--claude")
        self.assertEqual(deact.returncode, 0, deact.stderr)
        self.assertIn("[cli]", deact.stdout)
        self.assertIn("unlinked  agent-skills", deact.stdout)
        self.assertFalse(entry_link.is_symlink())
        self.assertFalse((runtime_root / "current").is_symlink())
        self.assertEqual([p for p in runtime_root.iterdir() if p.name.startswith("g0")], [])
        self.assertTrue((runtime_root / ".runtime.lock").exists())
        self.assertFalse((self.home / ".agents/skills/check-skills").is_symlink())
        # 再実行しても冪等に成功する
        self.assertEqual(self.link("--claude").returncode, 0)

        # 3. runtime_root 不存在で壊れた自管理 entry_link だけある場合はディレクトリを作らず entry_link のみ解除
        shutil.rmtree(runtime_root)
        self.bin_dir.mkdir(parents=True, exist_ok=True)
        entry_link.symlink_to(runtime_root / "current/bin/agent-skills")
        broken_clean = self.link("--claude")
        self.assertEqual(broken_clean.returncode, 0, broken_clean.stderr)
        self.assertFalse(entry_link.is_symlink())
        self.assertFalse(runtime_root.exists())

        # 4. 別 checkout 所有（other_alive）は --claude 単体で保持し、--takeover-runtime 明示時はエラー停止
        repo2 = self.base / "checkout-other"
        self._copy_repo(repo2)
        self._init_git(repo2)
        self.assertEqual(self.link("--codex", repo=repo2).returncode, 0)

        keep_alive = self.link("--claude")
        self.assertEqual(keep_alive.returncode, 0, keep_alive.stderr)
        self.assertTrue(entry_link.is_symlink())
        self.assertTrue((runtime_root / "current").is_symlink())
        self.assertNotIn("unlinked  agent-skills", keep_alive.stdout)

        deny_alive = self.link("--claude", "--takeover-runtime")
        self.assertEqual(deny_alive.returncode, 1)
        self.assertIn("現在も存在します", deny_alive.stderr)
        self.assertTrue(entry_link.is_symlink())

        # 5. other_missing: --takeover-runtime なしは案内付き保持、ありで一括解除
        shutil.rmtree(repo2)
        keep_missing = self.link("--claude")
        self.assertEqual(keep_missing.returncode, 0, keep_missing.stderr)
        self.assertIn("--claude --takeover-runtime", keep_missing.stderr)
        self.assertTrue(entry_link.is_symlink())

        takeover_clean = self.link("--claude", "--takeover-runtime")
        self.assertEqual(takeover_clean.returncode, 0, takeover_clean.stderr)
        self.assertIn("unlinked  agent-skills", takeover_clean.stdout)
        self.assertFalse(entry_link.is_symlink())
        self.assertFalse((runtime_root / "current").is_symlink())
        self.assertEqual([p for p in runtime_root.iterdir() if p.name.startswith("g0")], [])

        # 6. current が先に消えた中断後の再実行でも残存する自管理世代が片付くこと、および破損世代・他者実体の保護
        self.assertEqual(self.link("--codex").returncode, 0)
        leftover_gen = (runtime_root / "current").resolve()
        (runtime_root / "current").unlink()
        entry_link.unlink()
        resume_clean = self.link("--claude")
        self.assertEqual(resume_clean.returncode, 0, resume_clean.stderr)
        self.assertIn("unlinked  runtime", resume_clean.stdout)
        self.assertNotIn("unlinked  agent-skills", resume_clean.stdout)
        self.assertFalse(leftover_gen.exists(), "current 欠損後も再実行で自管理世代を片付けるべき")

        self.assertEqual(self.link("--codex").returncode, 0)
        cur_gen = (runtime_root / "current").resolve()
        (cur_gen / ".agent-skills-checkout").unlink()
        entry_link.unlink()
        entry_link.write_text("#!/bin/sh\necho foreign\n", encoding="utf-8")
        entry_link.chmod(0o755)

        corrupt_takeover = self.link("--claude", "--takeover-runtime")
        self.assertEqual(corrupt_takeover.returncode, 0, corrupt_takeover.stderr)
        self.assertTrue(cur_gen.is_dir(), "破損メタデータの世代ディレクトリは削除しない")
        self.assertTrue((runtime_root / "current").is_symlink(), "破損メタデータ世代を指す current は削除しない")
        self.assertTrue(entry_link.is_file() and not entry_link.is_symlink(), "他者実体バイナリは保護する")
        self.assertNotIn("unlinked  agent-skills", corrupt_takeover.stdout)

        # .agent-skills-checkout が自 checkout でも .agent-skills-meta が壊れた JSON の世代は保護する
        entry_link.unlink()
        (runtime_root / "current").unlink()
        shutil.rmtree(cur_gen)
        self.assertEqual(self.link("--codex").returncode, 0)
        bad_json_gen = (runtime_root / "current").resolve()
        (bad_json_gen / ".agent-skills-meta").write_text("{broken json", encoding="utf-8")
        res_bad_json = self.link("--claude")
        self.assertEqual(res_bad_json.returncode, 0, res_bad_json.stderr)
        self.assertTrue(bad_json_gen.is_dir(), "JSON が破損した世代ディレクトリは削除しない")
        shutil.rmtree(bad_json_gen)

        # .runtime.lock のみ残る空の runtime ディレクトリでは再度の --claude がそのまま通過する
        repeat_claude = self.link("--claude")
        self.assertEqual(repeat_claude.returncode, 0, repeat_claude.stderr)
        self.assertNotIn("unlinked  runtime", repeat_claude.stdout)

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
            "--codex",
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
            # 5. ローカル import の同梱漏れをビルド時に検出すること
            wf_src = repo / "scripts/workflow.py"
            wf_src_orig = wf_src.read_text(encoding="utf-8")
            wf_src.write_text("import missing_local_helper\n" + wf_src_orig, encoding="utf-8")
            imp_bad = run_cmd(*build, "--check")
            self.assertNotEqual(imp_bad.returncode, 0)
            self.assertIn("ローカル import 'missing_local_helper'", imp_bad.stderr)
            wf_src.write_text(wf_src_orig, encoding="utf-8")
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

    def test_safe_exec_dir_contract_is_unified_in_safe_env(self) -> None:
        import importlib.util

        def load(name: str, rel: str):
            spec = importlib.util.spec_from_file_location(name, REPO_ROOT / rel)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod

        safe_env = load("ag_safe_env_check", "scripts/safe_env.py")
        dispatch_mod = load("ag_dispatch_check", "scripts/agent-skills-dispatch.py")
        runtime_mod = load("ag_runtime_check", "scripts/runtime-install.py")
        providers_mod = load("ag_providers_check", "scripts/review_providers.py")
        check_skills_mod = load("ag_check_skills_check", "scripts/check_skills.py")

        # 全 4 箇所が共通 scripts/safe_env.py の関数を共有していること
        safe_env_file = (REPO_ROOT / "scripts/safe_env.py").resolve()
        for fn in (
            dispatch_mod.build_safe_path,
            runtime_mod.is_safe_exec_dir,
            providers_mod.resolve_cli,
            check_skills_mod.clean_child_env,
        ):
            self.assertEqual(Path(fn.__code__.co_filename).resolve(), safe_env_file)
        # check_skills の agy 探索も review_providers.resolve_agy 経由（safe_env.resolve_cli）
        self.assertEqual(
            Path(check_skills_mod.resolve_agy.__code__.co_filename).resolve(),
            (REPO_ROOT / "scripts/review_providers.py").resolve(),
        )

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
            extra_ws = base / "extra-repo"
            extra_ws.mkdir()
            (extra_ws / ".git").mkdir()
            extra_bin = extra_ws / "bin"
            extra_bin.mkdir()

            old_cwd = Path.cwd()
            try:
                os.chdir(ws_dir)
                for cand, expected in (
                    (safe_dir, True),
                    (ww_dir, False),
                    (ws_sub, False),
                    (sym_to_ws, False),
                    (base / "missing", False),
                ):
                    with self.subTest(candidate=cand.name):
                        self.assertEqual(safe_env.is_safe_exec_dir(cand, check_workspace=True), expected)
                # extra_dirs (--cd 相当) 配下の bin も除外されること
                self.assertFalse(safe_env.is_safe_exec_dir(extra_bin, check_workspace=True, extra_dirs=(extra_ws,)))

                # resolve_cli はディレクトリが安全でも world-writable な実行ファイル実体を拒否すること
                good_bin = safe_dir / "fake-tool-ok"
                good_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
                good_bin.chmod(0o755)
                bad_bin = safe_dir / "fake-tool-ww"
                bad_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
                bad_bin.chmod(0o777)
                old_path = os.environ.get("PATH")
                try:
                    os.environ["PATH"] = str(safe_dir)
                    self.assertEqual(safe_env.resolve_cli("fake-tool-ok"), str(good_bin))
                    self.assertIsNone(safe_env.resolve_cli("fake-tool-ww"))
                finally:
                    if old_path is None:
                        os.environ.pop("PATH", None)
                    else:
                        os.environ["PATH"] = old_path

                # dispatch は import 前に world-writable / group-writable な safe_env.py・config.json・親 dir を拒否すること
                tampered_dir = base / "tampered-dispatch"
                tampered_dir.mkdir(mode=0o755)
                shutil.copy2(REPO_ROOT / "scripts/agent-skills-dispatch.py", tampered_dir / "dispatch.py")
                shutil.copy2(REPO_ROOT / "scripts/safe_env.py", tampered_dir / "safe_env.py")
                (tampered_dir / "config.json").write_text("{}", encoding="utf-8")
                (tampered_dir / "config.json").chmod(0o644)
                for mode_target, bad_mode, restore_mode, sub_args in (
                    (tampered_dir / "safe_env.py", 0o666, 0o644, ["--help"]),
                    (tampered_dir / "safe_env.py", 0o664, 0o644, ["--help"]),
                    (tampered_dir, 0o775, 0o755, ["--help"]),
                    (tampered_dir / "config.json", 0o664, 0o644, ["--version"]),
                ):
                    mode_target.chmod(bad_mode)
                    try:
                        tampered_res = subprocess.run(
                            [sys.executable, "-I", "-S", "-B", str(tampered_dir / "dispatch.py"), *sub_args],
                            capture_output=True,
                            text=True,
                            check=False,
                        )
                        self.assertNotEqual(tampered_res.returncode, 0)
                        self.assertIn("所有者または権限が安全ではありません", tampered_res.stderr)
                    finally:
                        mode_target.chmod(restore_mode)

                # cwd=/ および cwd=$HOME での build_safe_path の要素保持・順序維持を直接検証
                os.chdir(Path("/"))
                root_safe = safe_env.build_safe_path("/usr/bin:/bin", "/usr/bin/python3", "/bin/bash").split(os.pathsep)
                self.assertIn("/usr/bin", root_safe)
                self.assertIn("/bin", root_safe)

                # 呼び出し元の優先順（safe_dir > /usr/bin）を保つこと
                ordered_safe = safe_env.build_safe_path(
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
                    home_safe = safe_env.build_safe_path(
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
