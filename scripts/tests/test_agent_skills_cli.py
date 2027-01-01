#!/usr/bin/env python3
"""専用 CLI `agent-skills` の checkout 直接参照と移行動作を確認するテスト。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from _helpers import REPO_ROOT, clone_tree, init_git_repo, load_script_module, run_cmd, write_executable


class AgentSkillsCliIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._tpl_temp = tempfile.TemporaryDirectory(prefix="agent-skills-cli-tpl-")
        cls._tpl_checkout = Path(cls._tpl_temp.name).resolve() / "checkout"
        cls._tpl_checkout.mkdir()
        for rel in (".agent-skills-root", "dist", "scripts", "skills", "targets", "references"):
            src = REPO_ROOT / rel
            if src.is_dir():
                shutil.copytree(src, cls._tpl_checkout / rel, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            elif src.is_file():
                shutil.copy2(src, cls._tpl_checkout / rel)
        tpl_home = Path(cls._tpl_temp.name).resolve() / "home"
        tpl_home.mkdir()
        tpl_env = {
            "HOME": str(tpl_home),
            "XDG_CONFIG_HOME": str(tpl_home / ".config"),
            "PATH": os.environ.get("PATH", ""),
        }
        init_git_repo(cls._tpl_checkout, branch="main", env=tpl_env, initial_commit=False)
        run_cmd("git", "add", "-A", cwd=cls._tpl_checkout, env=tpl_env, check=True)
        run_cmd("git", "commit", "-qm", "init", cwd=cls._tpl_checkout, env=tpl_env, check=True)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tpl_temp.cleanup()

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="agent-skills-cli-")
        self.base = Path(self.temp.name).resolve()
        self.home = self.base / "home"
        self.home.mkdir()
        self.bin_dir = self.base / "bin"
        self.bin_dir.mkdir()
        self.fake_bin = self.base / "fake-bin"
        self.fake_bin.mkdir()
        self._install_cli_stubs()
        self.checkout = self.base / "checkout"
        self._clone_checkout(self.checkout)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _install_cli_stubs(self) -> None:
        stubs = {
            "agy": (
                "#!/bin/sh\n"
                'if [ "$1" = --version ]; then\n'
                '  printf "agy 1.5.24\\n"\n'
                'elif [ "$1" = models ]; then\n'
                '  printf "gemini-4-carbon-high\\ngemini-4-hydrogen-high\\ngemini-4-neon-high\\n"\n'
                'elif [ "$1" = -p ] && [ "$2" = /skills ]; then\n'
                '  printf \'{"command":{"data":{"skills":[]}}}\\n\'\n'
                "else\n"
                "  exit 2\n"
                "fi\n"
            ),
            "claude": "#!/bin/sh\nexit 1\n",
            "codex": "#!/bin/sh\nexit 1\n",
            "gh": "#!/bin/sh\nexit 1\n",
        }
        for name, content in stubs.items():
            write_executable(self.fake_bin / name, content)

    def _clone_checkout(self, dst: Path) -> None:
        clone_tree(self._tpl_checkout, dst)

    def _base_env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        env = {
            "HOME": str(self.home),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_CACHE_HOME": str(self.home / ".cache"),
            "XDG_DATA_HOME": str(self.home / ".local/share"),
            "XDG_STATE_HOME": str(self.home / ".local/state"),
            "CLAUDE_CONFIG_DIR": str(self.home / ".claude"),
            "CODEX_HOME": str(self.home / ".codex"),
            "AGENT_SKILLS_BIN_DIR": str(self.bin_dir),
            "AGENT_SKILLS_PYTHON": sys.executable,
            "PATH": os.pathsep.join((str(self.bin_dir), str(self.fake_bin), os.environ.get("PATH", ""))),
        }
        if extra:
            env.update(extra)
        return env

    def _link(self, *args: str, checkout: Path | None = None, env: dict[str, str] | None = None, check: bool = False) -> subprocess.CompletedProcess[str]:
        target_checkout = checkout or self.checkout
        return run_cmd(
            "bash",
            target_checkout / "scripts/link-skills.sh",
            *args,
            cwd=target_checkout,
            env=env or self._base_env(),
            check=check,
        )

    def test_cli_direct_reference_help_version_and_product_guards(self) -> None:
        env = self._base_env()
        self._link("--antigravity", env=env, check=True)

        cli = self.bin_dir / "agent-skills"
        self.assertTrue(cli.is_symlink())
        self.assertEqual(cli.resolve(), (self.checkout / "scripts/agent-skills").resolve())

        cfg_path = self.home / ".config/agent-skills/cli.json"
        self.assertTrue(cfg_path.is_file())
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        self.assertEqual(cfg["schema_version"], 2)
        self.assertEqual(cfg["installed_products"], ["antigravity"])
        self.assertEqual(cfg["installed_product"], "antigravity")

        help_res = run_cmd(cli, "help", env=env, check=True)
        self.assertIn("導入済み CLI 製品: antigravity", help_res.stdout)
        self.assertIn("review", help_res.stdout)

        ver_res = run_cmd(cli, "version", env=env, check=True)
        self.assertIn(f"checkout: {self.checkout}", ver_res.stdout)
        self.assertIn("installed_products: antigravity", ver_res.stdout)
        expected_head = run_cmd("git", "rev-parse", "HEAD", cwd=self.checkout, env=env, check=True).stdout.strip()
        self.assertIn(f"commit: {expected_head}", ver_res.stdout)

        # 親環境の GIT_DIR が別リポジトリを指していても checkout 自身の commit を返す
        other_repo = init_git_repo(self.base / "other-repo", branch="main", env=env)
        polluted_env = {**env, "GIT_DIR": str(other_repo / ".git")}
        ver_polluted = run_cmd(cli, "version", env=polluted_env, check=True)
        self.assertIn(f"commit: {expected_head}", ver_polluted.stdout)

        # Antigravity 導入中に codex 専用 worktree を呼ぶと拒否される
        bad_scope = run_cmd(cli, "worktree", "--help", env=env, check=False)
        self.assertEqual(bad_scope.returncode, 1)
        self.assertIn("codex 向け", bad_scope.stderr)

        # 未定義サブコマンド（旧 switch-skills を含む）は終了コード 2
        retired = run_cmd(cli, "switch-skills", "codex", env=env, check=False)
        self.assertEqual(retired.returncode, 2)
        self.assertIn("未定義のサブコマンド", retired.stderr)

        unknown = run_cmd(cli, "no-such-cmd", env=env, check=False)
        self.assertEqual(unknown.returncode, 2)

        # checkout 正本スクリプトの編集が再リンクなしで即反映される
        todo_script = self.checkout / "skills/list-github-todos/scripts/github-todo.sh"
        write_executable(todo_script, "#!/usr/bin/env bash\necho DIRECT_EDIT_REFLECTED\n")
        direct_res = run_cmd(cli, "list-github-todos", env=env, check=True)
        self.assertIn("DIRECT_EDIT_REFLECTED", direct_res.stdout)

    def test_multi_env_cli_product_routing_and_fail_close(self) -> None:
        env = self._base_env()
        self._link("--all", env=env, check=True)
        cli = self.bin_dir / "agent-skills"
        cfg_path = self.home / ".config/agent-skills/cli.json"
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        self.assertEqual(cfg["schema_version"], 2)
        self.assertEqual(cfg["installed_products"], ["antigravity", "codex", "opencode"])
        self.assertIsNone(cfg["installed_product"])

        ver = run_cmd(cli, "version", env=env, check=True)
        self.assertIn("installed_products: antigravity, codex, opencode", ver.stdout)

        # 検証用スタブで受け取った AGENT_SKILLS_PRODUCT と引数をそのまま返す
        write_executable(
            self.checkout / "scripts/review.py",
            'import json, os, sys\nprint(json.dumps({"product": os.environ.get("AGENT_SKILLS_PRODUCT"), "args": sys.argv[1:]}))\n',
        )
        write_executable(
            self.checkout / "scripts/worktree.py",
            'import json, os, sys\nprint(json.dumps({"product": os.environ.get("AGENT_SKILLS_PRODUCT"), "args": sys.argv[1:]}))\n',
        )
        write_executable(
            self.checkout / "skills/list-github-todos/scripts/github-todo.sh",
            '#!/usr/bin/env bash\nprintf "PROD=%s ARGS=%s\\n" "${AGENT_SKILLS_PRODUCT:-unset}" "$*"\n',
        )

        # 1. --product <id> と --product=<id> の双方で正しくルーティングされ、--product 自体は消費される
        codex_res = run_cmd(cli, "review", "--product", "codex", "exec", "changes", "demo", env=env, check=True)
        self.assertEqual(json.loads(codex_res.stdout), {"product": "codex", "args": ["exec", "changes", "demo"]})
        ag_res = run_cmd(cli, "review", "--product=antigravity", "new-run", "changes", "demo", env=env, check=True)
        self.assertEqual(json.loads(ag_res.stdout), {"product": "antigravity", "args": ["new-run", "changes", "demo"]})

        # 2. 複数 CLI 製品導入時に製品依存コマンドで --product を省略すると終了コード 2 でフェイルクローズする（位置引数迂回も不可）
        for sub in ("review", "configure-reviews", "magi", "check-skills", "update-skills"):
            ambiguous = run_cmd(cli, sub, env=env, check=False)
            self.assertEqual(ambiguous.returncode, 2, f"{sub}: {ambiguous.stderr}")
            self.assertIn("--product", ambiguous.stderr)
        for sub, pos in (("check-skills", "codex"), ("update-skills", "antigravity")):
            bypass = run_cmd(cli, sub, pos, env=env, check=False)
            self.assertEqual(bypass.returncode, 2, f"{sub} {pos}: {bypass.stderr}")
            self.assertIn("--product", bypass.stderr)

        # 2b. 専用 CLI 経由では configure-reviews auto --products で別製品を上書きできない
        cross_prod = run_cmd(cli, "configure-reviews", "--product", "codex", "auto", "--products", "claude-code", env=env, check=False)
        self.assertEqual(cross_prod.returncode, 2)
        self.assertIn("--products", cross_prod.stderr)

        # 3. 製品非依存コマンドは複数導入時でも --product なしで実行でき AGENT_SKILLS_PRODUCT を除去する
        neutral = run_cmd(cli, "list-github-todos", "repo:a/b", env={**env, "AGENT_SKILLS_PRODUCT": "stale"}, check=True)
        self.assertEqual(neutral.stdout.strip(), "PROD=unset ARGS=repo:a/b")

        # 4. codex 専用 worktree は複数導入時も省略/codex 明示で動作し、antigravity/opencode 指定は終了コード 2 で拒否
        wt_default = run_cmd(cli, "worktree", "status", env=env, check=True)
        self.assertEqual(json.loads(wt_default.stdout), {"product": "codex", "args": ["status"]})
        wt_explicit = run_cmd(cli, "worktree", "--product", "codex", "status", env=env, check=True)
        self.assertEqual(json.loads(wt_explicit.stdout), {"product": "codex", "args": ["status"]})
        wt_wrong = run_cmd(cli, "worktree", "--product", "antigravity", "status", env=env, check=False)
        self.assertEqual(wt_wrong.returncode, 2)
        wt_wrong_oc = run_cmd(cli, "worktree", "--product", "opencode", "status", env=env, check=False)
        self.assertEqual(wt_wrong_oc.returncode, 2)

        # 4b. opencode 専用 delegate も複数導入時に省略/opencode 明示で動作し、codex/antigravity 指定は終了コード 2 で拒否
        write_executable(
            self.checkout / "scripts/delegate.py",
            'import json, os, sys\nprint(json.dumps({"product": os.environ.get("AGENT_SKILLS_PRODUCT"), "args": sys.argv[1:]}))\n',
        )
        del_default = run_cmd(cli, "delegate", "explore", "--prompt", "hi", env=env, check=True)
        self.assertEqual(json.loads(del_default.stdout), {"product": "opencode", "args": ["explore", "--prompt", "hi"]})
        del_explicit = run_cmd(cli, "delegate", "--product", "opencode", "explore", "--prompt", "hi", env=env, check=True)
        self.assertEqual(json.loads(del_explicit.stdout), {"product": "opencode", "args": ["explore", "--prompt", "hi"]})
        del_wrong = run_cmd(cli, "delegate", "--product", "codex", "explore", "--prompt", "hi", env=env, check=False)
        self.assertEqual(del_wrong.returncode, 2)

        # 5. 不正な製品・--product と位置引数の併用は終了コード 2
        bad_prod = run_cmd(cli, "review", "--product", "claude-code", "exec", env=env, check=False)
        self.assertEqual(bad_prod.returncode, 2)
        both_args = run_cmd(cli, "check-skills", "--product", "codex", "codex", env=env, check=False)
        self.assertEqual(both_args.returncode, 2)

        # 6. 旧 v1 形式 cli.json（schema_version なし）および不整合 v2 は拒否する
        cfg_path.write_text(json.dumps({"installed_product": "codex", "python_bin": sys.executable, "bash_bin": "/bin/bash"}), encoding="utf-8")
        v1_res = run_cmd(cli, "review", "exec", env=env, check=False)
        self.assertEqual(v1_res.returncode, 1)
        self.assertIn("未対応 schema_version", v1_res.stderr)
        cfg_path.write_text(
            json.dumps(
                {
                    "schema_version": 2,
                    "installed_products": ["antigravity", "codex"],
                    "installed_product": "codex",
                    "python_bin": sys.executable,
                    "bash_bin": "/bin/bash",
                }
            ),
            encoding="utf-8",
        )
        bad_v2 = run_cmd(cli, "version", env=env, check=False)
        self.assertEqual(bad_v2.returncode, 1)
        self.assertIn("整合していません", bad_v2.stderr)

        # 6b. サブコマンド直後以外に --product を置いた場合は位置ヒントを返す
        cfg_path.write_text(
            json.dumps(
                {
                    "schema_version": 2,
                    "installed_products": ["antigravity", "codex"],
                    "installed_product": None,
                    "python_bin": sys.executable,
                    "bash_bin": "/bin/bash",
                }
            ),
            encoding="utf-8",
        )
        misplaced = run_cmd(cli, "review", "exec", "--product", "codex", env=env, check=False)
        self.assertEqual(misplaced.returncode, 2)
        self.assertIn("サブコマンド直後", misplaced.stderr)
        misplaced_check = run_cmd(cli, "check-skills", "--refresh", "--product", "codex", env=env, check=False)
        self.assertEqual(misplaced_check.returncode, 2)
        self.assertIn("サブコマンド直後", misplaced_check.stderr)
        help_check = run_cmd(cli, "check-skills", "--help", env=env, check=True)
        self.assertIn("--refresh", help_check.stdout)

        # 7. safe_env.resolve_product() は --product と AGENT_SKILLS_PRODUCT の不一致をエラーにする
        safe_env_mod = load_script_module("safe_env_mismatch_test", self.checkout / "scripts/safe_env.py")
        old_env = os.environ.get("AGENT_SKILLS_PRODUCT")
        try:
            os.environ["AGENT_SKILLS_PRODUCT"] = "codex"
            self.assertEqual(safe_env_mod.resolve_product("codex"), "codex")
            with self.assertRaises(ValueError):
                safe_env_mod.resolve_product("antigravity")
        finally:
            if old_env is None:
                os.environ.pop("AGENT_SKILLS_PRODUCT", None)
            else:
                os.environ["AGENT_SKILLS_PRODUCT"] = old_env

    def test_additive_install_and_unlink_deactivates_cli(self) -> None:
        env = self._base_env()

        # --codex 導入で CLI が有効化される
        self._link("--codex", env=env, check=True)
        self.assertEqual((self.bin_dir / "agent-skills").resolve(), (self.checkout / "scripts/agent-skills").resolve())

        # --claude を追加導入しても Codex のリンクと CLI は維持される
        add_claude = self._link("--claude", env=env, check=True)
        self.assertNotIn("unlinked  agent-skills", add_claude.stdout)
        self.assertTrue((self.bin_dir / "agent-skills").is_symlink())
        self.assertTrue((self.home / ".codex/skills/check-skills").is_symlink())
        self.assertTrue((self.home / ".claude/skills/check-skills").is_symlink())

        # --unlink --codex で最後の CLI 製品を外すと自管理 CLI と cli.json が解除され、Claude は維持される
        unlinked = self._link("--unlink", "--codex", env=env, check=True)
        self.assertIn("unlinked  agent-skills", unlinked.stdout)
        self.assertFalse((self.bin_dir / "agent-skills").is_symlink())
        self.assertFalse((self.home / ".config/agent-skills/cli.json").exists())
        self.assertTrue((self.home / ".claude/skills/check-skills").is_symlink())

    def test_dirty_branch_warns_and_succeeds_and_foreign_entry_requires_backup_replace(self) -> None:
        env = self._base_env()
        run_cmd("git", "checkout", "-qb", "feature/dev", cwd=self.checkout, env=env, check=True)
        (self.checkout / "scripts/local_note.txt").write_text("dirty\n", encoding="utf-8")

        res = self._link("--antigravity", env=env)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("警告:", res.stderr)

        # 他者バイナリ衝突時は既定で停止し、--backup-replace で退避して置換できる
        cli = self.bin_dir / "agent-skills"
        cli.unlink()
        write_executable(cli, "#!/bin/sh\necho foreign\n")
        blocked = self._link("--antigravity", env=env)
        self.assertNotEqual(blocked.returncode, 0)
        self.assertIn("--backup-replace", blocked.stderr)

        replaced = self._link("--antigravity", "--backup-replace", env=env)
        self.assertEqual(replaced.returncode, 0, replaced.stderr)
        self.assertTrue(cli.is_symlink())
        self.assertEqual(len(list((self.home / ".local/state/agent-skills/backup").rglob("agent-skills"))), 1)

    def test_cli_direct_reference_runs_rename_run_and_update_skills(self) -> None:
        env = self._base_env()
        self._link("--antigravity", env=env, check=True)
        cli = self.bin_dir / "agent-skills"

        # dist 側入口を意図的に失敗スタブへ差し替え、checkout 正本が直接実行されることを保証する
        write_executable(
            self.checkout / "dist/antigravity/skills/rename-files/scripts/new-rename-files-run.sh",
            "#!/usr/bin/env bash\necho DIST_SHOULD_NOT_RUN >&2\nexit 99\n",
        )
        write_executable(
            self.checkout / "dist/antigravity/skills/update-skills/scripts/update.sh",
            "#!/usr/bin/env bash\necho DIST_SHOULD_NOT_RUN >&2\nexit 99\n",
        )

        # rename-run: checkout 正本から repo-root.sh を解決し artifacts/rename-files/ に作成できる
        rename_res = run_cmd(cli, "rename-run", env=env, check=True)
        created_dir = Path(rename_res.stdout.strip())
        self.assertTrue(created_dir.is_dir())
        self.assertEqual(created_dir.parent.resolve(), (self.checkout / "artifacts/rename-files").resolve())

        # update-skills: checkout 正本から repo-root.sh / dist-common.sh を解決し update-skills.sh --antigravity へ渡す
        updater = self.checkout / "scripts/update-skills.sh"
        write_executable(updater, '#!/usr/bin/env bash\nprintf "UPDATED:%s:%s\\n" "$1" "${AGENT_SKILLS_PRODUCT:-unset}"\n')
        update_res = run_cmd(cli, "update-skills", env=env, check=True)
        self.assertEqual(update_res.stdout.strip(), "UPDATED:--antigravity:unset")

        # checkout 正本 update.sh を AGENT_SKILLS_PRODUCT 未設定で直接実行すると明示エラーになる
        direct_no_prod = run_cmd(
            "bash",
            self.checkout / "skills/update-skills/scripts/update.sh",
            env=env,
            check=False,
        )
        self.assertEqual(direct_no_prod.returncode, 1)
        self.assertIn("AGENT_SKILLS_PRODUCT", direct_no_prod.stderr)

        probe_bin = self.base / "probe-bin"
        probe_bin.mkdir()
        prompt_capture = self.base / "probe-prompt.txt"
        write_executable(
            probe_bin / "agy",
            f"#!{sys.executable}\n"
            "import json, os, pathlib, sys\n"
            "if sys.argv[1:] == ['models']:\n"
            "    print('gemini-4-neon-high')\n"
            "    raise SystemExit(0)\n"
            "payload = json.loads(sys.stdin.read())\n"
            "pathlib.Path(os.environ['PROBE_CAPTURE']).write_text(payload['message']['content'], encoding='utf-8')\n"
            "model = sys.argv[sys.argv.index('--model') + 1]\n"
            "print(json.dumps({'event': 'init', 'init': {'model': model}}))\n"
            "print(json.dumps({'event': 'result', 'result': {'status': 'SUCCESS', 'response': 'OMNI_REVIEW_OK'}}))\n",
        )
        probe_env = {
            **env,
            "PATH": f"{probe_bin}:{env['PATH']}",
            "PROBE_CAPTURE": str(prompt_capture),
        }

        # フル checkout 相当（skills/ のみ存在・dist/ 未展開）で scripts/omni_review.py が skills/ 配下の probe.md を読める
        dist_backup = self.base / "dist-backup"
        shutil.move(str(self.checkout / "dist"), str(dist_backup))
        try:
            prompt_capture.unlink(missing_ok=True)
            full_probe = run_cmd(
                sys.executable,
                "-I",
                "-S",
                "-B",
                self.checkout / "scripts/omni_review.py",
                "probe",
                "--product",
                "antigravity",
                "--effort",
                "high",
                env=probe_env,
                check=True,
            )
            full_rows = {json.loads(line)["reviewer"]: json.loads(line) for line in full_probe.stdout.splitlines()}
            self.assertEqual(full_rows["neon"]["status"], "completed")
            self.assertIn("OMNI_REVIEW_OK", prompt_capture.read_text(encoding="utf-8"))
        finally:
            shutil.move(str(dist_backup), str(self.checkout / "dist"))

        # sparse checkout 相当（skills/ 未展開）でも configure-reviews probe が dist/<product> の probe.md を読める
        shutil.rmtree(self.checkout / "skills")
        prompt_capture.unlink(missing_ok=True)
        sparse_probe = run_cmd(cli, "configure-reviews", "probe", "--effort", "high", env=probe_env, check=True)
        sparse_rows = {json.loads(line)["reviewer"]: json.loads(line) for line in sparse_probe.stdout.splitlines()}
        self.assertEqual(sparse_rows["neon"]["status"], "completed")
        self.assertIn("OMNI_REVIEW_OK", prompt_capture.read_text(encoding="utf-8"))

    def test_dist_find_python_and_cli_launcher_guards(self) -> None:
        rel_dir = self.base / "rel-py"
        rel_dir.mkdir()
        fake_py39 = write_executable(
            rel_dir / "python",
            '#!/bin/sh\ncase "$*" in\n  *"(3, 9)"*) printf "OK\\n" ;;\n  *) printf "NG\\n" ;;\nesac\n',
        )
        fake_py311 = write_executable(
            self.bin_dir / "python3",
            '#!/bin/sh\ncase "$*" in\n  *"(3, 11)"*|*"(3, 9)"*) printf "OK\\n" ;;\n  *) printf "NG\\n" ;;\nesac\n',
        )
        non_python = write_executable(rel_dir / "always-zero", "#!/bin/sh\nexit 0\n")
        dist_common = self.checkout / "scripts/dist-common.sh"

        # 1. 上位版 (3, 11) が PATH にある場合は 3.9 の AGENT_SKILLS_PYTHON より上位版が優先される（update-skills で昇格可能）
        env_with_311 = self._base_env({"AGENT_SKILLS_PYTHON": str(fake_py39)})
        upgraded = run_cmd(
            "bash",
            "-c",
            'source "$1" && dist_find_python "(3, 11)" "(3, 9)"',
            "_",
            dist_common,
            env=env_with_311,
            check=True,
        )
        self.assertEqual(upgraded.stdout.strip(), str(fake_py311))

        # 2. 相対パスで venv symlink の AGENT_SKILLS_PYTHON を渡しても symlink 名を保った絶対パスに正規化される
        real_py311 = write_executable(
            self.base / "real-py311-bin",
            '#!/bin/sh\ncase "$*" in\n  *"(3, 11)"*|*"(3, 9)"*) printf "OK\\n" ;;\n  *) printf "NG\\n" ;;\nesac\n',
        )
        rel_py311 = rel_dir / "py311-link"
        rel_py311.symlink_to(real_py311)
        env_rel = self._base_env({"AGENT_SKILLS_PYTHON": "./rel-py/py311-link"})
        normalized = run_cmd(
            "bash",
            "-c",
            'source "$1" && dist_find_python "(3, 11)" "(3, 9)"',
            "_",
            dist_common,
            cwd=self.base,
            env=env_rel,
            check=True,
        )
        self.assertEqual(normalized.stdout.strip(), str(rel_py311))

        # 3. 終了コード 0 を返す非 Python コマンド (/bin/true 相当) や存在しないパスは無視してフォールバックする
        for bad_val in (str(non_python), str(self.base / "no-such-python")):
            fb = run_cmd(
                "bash",
                "-c",
                'source "$1" && dist_find_python "(3, 11)" "(3, 9)"',
                "_",
                dist_common,
                env=self._base_env({"AGENT_SKILLS_PYTHON": bad_val}),
                check=True,
            )
            self.assertEqual(fb.stdout.strip(), str(fake_py311))

        # safe_env.resolve_python も同様に相対 symlink 正規化・上位版優先・非 Python 除外・相対 PATH 除外を満たす
        safe_env_mod = load_script_module("safe_env_mod", self.checkout / "scripts/safe_env.py")
        old_cwd = Path.cwd()
        old_environ = os.environ.copy()
        try:
            os.chdir(self.base)
            os.environ.clear()
            os.environ.update({"PATH": f".{os.pathsep}{self.bin_dir}", "HOME": str(self.home), "AGENT_SKILLS_PYTHON": "./rel-py/py311-link"})
            self.assertEqual(safe_env_mod.resolve_python((3, 11)), str(rel_py311))
            os.environ["AGENT_SKILLS_PYTHON"] = str(fake_py39)
            self.assertEqual(safe_env_mod.resolve_python((3, 11)), str(fake_py311))
            os.environ["AGENT_SKILLS_PYTHON"] = str(non_python)
            self.assertEqual(safe_env_mod.resolve_python((3, 11)), str(fake_py311))
            write_executable(self.base / "rel-only-tool", "#!/bin/sh\nexit 0\n")
            self.assertIsNone(safe_env_mod.resolve_cli("rel-only-tool"))
        finally:
            os.chdir(old_cwd)
            os.environ.clear()
            os.environ.update(old_environ)

        # 4. cli.json に相対 python_bin が入っていた場合でも os.execv 経路で別ディレクトリの相対バイナリを実行せず再解決する
        fake_py311.unlink()
        env = self._base_env()
        self._link("--antigravity", env=env, check=True)
        cli = self.bin_dir / "agent-skills"
        cfg_path = self.home / ".config/agent-skills/cli.json"
        poison_cwd = self.base / "poison-project"
        (poison_cwd / ".venv/bin").mkdir(parents=True)
        poison_marker = self.base / "poison-ran"
        write_executable(
            poison_cwd / ".venv/bin/python",
            f'#!/bin/sh\ntouch "{poison_marker}"\nexit 99\n',
        )
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg["python_bin"] = ".venv/bin/python"
        cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
        safe_ver = run_cmd(cli, "version", cwd=poison_cwd, env=env, check=True)
        self.assertNotIn("python: .venv/bin/python", safe_ver.stdout)
        self.assertIn(f"python: {sys.executable}", safe_ver.stdout)
        safe_exec = run_cmd(cli, "review", "--help", cwd=poison_cwd, env=env, check=True)
        self.assertFalse(poison_marker.exists())
        self.assertIn("new-run", safe_exec.stdout)

        # 5. dist-common.sh 欠損時は check_skills.py が要確認を報告し、ランチャーもエラー終了する
        dist_common_backup = self.base / "dist-common.sh.bak"
        shutil.move(str(dist_common), str(dist_common_backup))
        try:
            diag_res = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(self.checkout / "scripts/check_skills.py"),
                    "--product",
                    "antigravity",
                ],
                env=env,
                capture_output=True,
                text=True,
                errors="replace",
                timeout=15,
                check=False,
            )
            self.assertEqual(diag_res.returncode, 0, diag_res.stderr)
            self.assertIn("dist-common.sh", diag_res.stdout)
            self.assertIn("読み込めません", diag_res.stdout)
            self.assertIn(f"使用する CLI: `{self.fake_bin / 'agy'}`", diag_res.stdout)
            self.assertIn("Antigravity の採用状態", diag_res.stdout)
            self.assertNotIn("読み取れなかったため", diag_res.stdout)
            missing_lib = run_cmd(cli, "version", env=env, check=False)
            self.assertEqual(missing_lib.returncode, 1)
            self.assertIn("dist-common.sh", missing_lib.stderr)
        finally:
            shutil.move(str(dist_common_backup), str(dist_common))

    def test_cli_manifest_helpers_and_product_env(self) -> None:
        manifest = load_script_module("cli_manifest_test", self.checkout / "scripts/cli_manifest.py")
        commands = manifest.command_map()
        cli_map = manifest.cli_commands_map()
        self.assertEqual(len(manifest.COMMANDS), 10)
        self.assertEqual(set(commands), {
            "review",
            "configure-reviews",
            "worktree",
            "delegate",
            "check-skills",
            "list-github-todos",
            "git-pr-state",
            "update-skills",
            "rename-run",
            "magi",
        })
        self.assertTrue(manifest.requires_product_flag(commands["review"]))
        self.assertFalse(manifest.requires_product_flag(commands["worktree"]))
        self.assertFalse(manifest.requires_product_flag(commands["delegate"]))
        self.assertFalse(manifest.requires_product_flag(commands["list-github-todos"]))
        self.assertTrue(manifest.is_command_for_product(commands["review"], "codex"))
        self.assertTrue(manifest.is_command_for_product(commands["review"], "antigravity"))
        self.assertTrue(manifest.is_command_for_product(commands["review"], "opencode"))
        self.assertTrue(manifest.is_command_for_product(commands["check-skills"], "codex"))
        self.assertTrue(manifest.is_command_for_product(commands["worktree"], "codex"))
        self.assertFalse(manifest.is_command_for_product(commands["worktree"], "antigravity"))
        self.assertFalse(manifest.is_command_for_product(commands["worktree"], "opencode"))
        self.assertTrue(manifest.is_command_for_product(commands["delegate"], "opencode"))
        self.assertFalse(manifest.is_command_for_product(commands["delegate"], "codex"))
        self.assertFalse(manifest.is_command_for_product(commands["delegate"], "antigravity"))
        self.assertEqual(commands["review"].script_ref, "scripts/review.py")
        self.assertEqual(commands["review"].interpreter, "python")
        self.assertTrue(commands["review"].pass_product_env)
        self.assertEqual(commands["list-github-todos"].script_ref, "scripts/github-todo.sh")
        self.assertEqual(commands["list-github-todos"].interpreter, "bash")
        self.assertFalse(commands["list-github-todos"].pass_product_env)
        self.assertEqual(cli_map["scripts/worktree.py"], "agent-skills worktree")
        script_map = manifest.script_command_map()
        self.assertIs(script_map["scripts/worktree.py"], commands["worktree"])
        self.assertEqual(len(script_map), len(manifest.COMMANDS))

        bad_ext = manifest.CommandSpec("bad", "any", "skills/foo/scripts/run.rb", False, "bad")
        with self.assertRaises(ValueError):
            _ = bad_ext.interpreter

        dup_name = (
            manifest.CommandSpec("dup", "any", "skills/a/scripts/a.py", False, "a"),
            manifest.CommandSpec("dup", "any", "skills/b/scripts/b.py", False, "b"),
        )
        with self.assertRaises(ValueError):
            manifest.command_map(dup_name)
        with self.assertRaises(ValueError):
            manifest.cli_commands_map(dup_name)

        dup_ref = (
            manifest.CommandSpec("one", "any", "skills/a/scripts/same.py", False, "a"),
            manifest.CommandSpec("two", "any", "skills/b/scripts/same.py", False, "b"),
        )
        with self.assertRaises(ValueError):
            manifest.script_command_map(dup_ref)
        with self.assertRaises(ValueError):
            manifest.cli_commands_map(dup_ref)

        # pass_product_env に応じて AGENT_SKILLS_PRODUCT が設定・除去されること
        env = self._base_env()
        self._link("--antigravity", env=env, check=True)
        cli = self.bin_dir / "agent-skills"
        write_executable(
            self.checkout / "scripts/check_skills.py",
            'import os\nprint("PROD=" + os.environ.get("AGENT_SKILLS_PRODUCT", "unset"))\n',
        )
        write_executable(
            self.checkout / "skills/list-github-todos/scripts/github-todo.sh",
            '#!/usr/bin/env bash\nprintf "PROD=%s\\n" "${AGENT_SKILLS_PRODUCT:-unset}"\n',
        )
        res_with_env = run_cmd(cli, "check-skills", env=env, check=True)
        self.assertEqual(res_with_env.stdout.strip(), "PROD=antigravity")
        res_without_env = run_cmd(cli, "list-github-todos", env={**env, "AGENT_SKILLS_PRODUCT": "stale"}, check=True)
        self.assertEqual(res_without_env.stdout.strip(), "PROD=unset")
        help_res = run_cmd(cli, "help", env=env, check=True)
        self.assertIn("実装（changes）レビュー", help_res.stdout)

        # dist/cli-targets.txt がシンボリックリンクの場合は採用せず拒否する
        cli_targets = self.checkout / "dist/cli-targets.txt"
        external_targets = self.base / "external-cli-targets.txt"
        external_targets.write_text(cli_targets.read_text(encoding="utf-8"), encoding="utf-8")
        cli_targets.unlink()
        cli_targets.symlink_to(external_targets)
        symlink_res = run_cmd(cli, "check-skills", env=env, check=False)
        self.assertEqual(symlink_res.returncode, 1)
        self.assertIn("未対応の製品があります: antigravity", symlink_res.stderr)


if __name__ == "__main__":
    unittest.main()
