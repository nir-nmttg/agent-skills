"""委任用 worktree.py の準備・差分確認・反映・片づけ・復旧契約を確認するテスト。"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from _helpers import REPO_ROOT as ROOT, init_git_repo, run_cmd as run


class WorktreeTests(unittest.TestCase):
    def _setup_worktree_script(self, root: Path) -> Path:
        skills = root / "agent-skills"
        (skills / "scripts").mkdir(parents=True)
        (skills / ".agent-skills-root").write_text("test\n", encoding="utf-8")
        for name in ("safe_env.py", "git_state.py", "worktree.py"):
            shutil.copy2(ROOT / "scripts" / name, skills / "scripts" / name)
        return skills / "scripts/worktree.py"

    def test_worktree_supports_product_scoping_and_link_deps(self):
        with TemporaryDirectory(prefix="delegation-scripts-") as temp:
            root = Path(temp)
            repo = init_git_repo(root / "project")
            (repo / ".gitignore").write_text("node_modules/\ntarget/\n", encoding="utf-8")
            (repo / "node_modules").mkdir()
            (repo / "node_modules/pkg.txt").write_text("dep\n", encoding="utf-8")
            (repo / "packages/web/node_modules").mkdir(parents=True)
            (repo / "packages/web/package.json").write_text('{"name":"web"}\n', encoding="utf-8")
            (repo / "packages/web/node_modules/nested.txt").write_text("nested\n", encoding="utf-8")
            (repo / "target").mkdir()
            (repo / "target/build.out").write_text("artifact\n", encoding="utf-8")
            (repo / "AGENTS.md").write_text("project rule\n", encoding="utf-8")
            (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
            run("git", "add", ".gitignore", "AGENTS.md", "app.py", "packages/web/package.json", cwd=repo)
            run("git", "commit", "-qm", "add files", cwd=repo)

            wt = self._setup_worktree_script(root)
            wt_run = Path(
                run(
                    sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "claude-code",
                    "--cd", repo, "--link-deps", "--include-instructions",
                    "--lock-command", "/tmp/locked.sh", cwd=repo,
                ).stdout.strip()
            )
            self.assertEqual(wt_run.parent.name, "claude-code")
            self.assertTrue((wt_run / "worktree/node_modules").is_symlink())
            self.assertTrue((wt_run / "worktree/packages/web/node_modules").is_symlink())
            self.assertFalse((wt_run / "worktree/target").exists())
            prompt_text = (wt_run / "prompt.md").read_text(encoding="utf-8")
            self.assertIn("project rule", prompt_text)
            self.assertIn("/tmp/locked.sh", prompt_text)
            (wt_run / "worktree/app.py").write_text("x = 2\n", encoding="utf-8")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", wt_run, cwd=repo)
            self.assertNotIn("node_modules", (wt_run / "diff.patch").read_text(encoding="utf-8"))
            # 未反映の通常 cleanup はエラー終了コード 2、--discard で破棄可能
            self.assertEqual(run(sys.executable, "-I", "-S", "-B", wt, "cleanup", wt_run, cwd=repo, check=False).returncode, 2)
            run(sys.executable, "-I", "-S", "-B", wt, "cleanup", "--discard", wt_run, cwd=repo)
            self.assertFalse((wt_run / "worktree").exists())

    def test_worktree_applies_plain_mv_and_rm_without_git_write(self):
        with TemporaryDirectory(prefix="worktree-mv-rm-") as temp:
            root = Path(temp)
            repo = init_git_repo(root / "project")
            (repo / "old_name.py").write_text("VALUE = 1\n", encoding="utf-8")
            (repo / "remove_me.py").write_text("DEAD = True\n", encoding="utf-8")
            run("git", "add", "old_name.py", "remove_me.py", cwd=repo)
            run("git", "commit", "-qm", "seed files", cwd=repo)

            wt = self._setup_worktree_script(root)
            wt_run = Path(
                run(
                    sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "antigravity",
                    "--cd", repo, cwd=repo,
                ).stdout.strip()
            )
            # git mv / git rm を使わず通常の rename / unlink のみ行う
            (wt_run / "worktree/old_name.py").rename(wt_run / "worktree/new_name.py")
            (wt_run / "worktree/remove_me.py").unlink()

            run(sys.executable, "-I", "-S", "-B", wt, "diff", wt_run, cwd=repo)
            # 未反映の通常 cleanup はエラー終了コード 2 で worktree を消さない
            self.assertEqual(run(sys.executable, "-I", "-S", "-B", wt, "cleanup", wt_run, cwd=repo, check=False).returncode, 2)
            self.assertTrue((wt_run / "worktree/new_name.py").is_file())

            run(sys.executable, "-I", "-S", "-B", wt, "apply", "--keep", wt_run, cwd=repo)
            self.assertFalse((repo / "old_name.py").exists())
            self.assertFalse((repo / "remove_me.py").exists())
            self.assertEqual((repo / "new_name.py").read_text(encoding="utf-8"), "VALUE = 1\n")
            self.assertTrue((wt_run / "worktree").is_dir())
            run(sys.executable, "-I", "-S", "-B", wt, "cleanup", wt_run, cwd=repo)
            self.assertFalse((wt_run / "worktree").exists())

    def test_worktree_apply_cleanup_cases(self):
        with TemporaryDirectory(prefix="worktree-apply-cleanup-") as temp:
            root = Path(temp)
            wt = self._setup_worktree_script(root)

            def setup_repo_and_run(name: str, initial_text: str = "x = 1\n") -> tuple[Path, Path]:
                repo = init_git_repo(root / name / "project")
                (repo / "app.py").write_text(initial_text, encoding="utf-8")
                run("git", "add", "app.py", cwd=repo)
                run("git", "commit", "-qm", "seed", cwd=repo)
                wt_run = Path(
                    run(
                        sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "antigravity",
                        "--cd", repo, cwd=repo,
                    ).stdout.strip()
                )
                return repo, wt_run

            # 1. 正常系: 既定 apply で反映・applied.patch 作成・worktree 削除まで完了（旧 --cleanup は拒否）
            repo1, run1 = setup_repo_and_run("ok")
            (run1 / "worktree/app.py").write_text("x = 2\n", encoding="utf-8")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run1, cwd=repo1)
            self.assertEqual(run(sys.executable, "-I", "-S", "-B", wt, "apply", "--cleanup", run1, cwd=repo1, check=False).returncode, 2)
            ok = run(sys.executable, "-I", "-S", "-B", wt, "apply", run1, cwd=repo1)
            self.assertEqual((repo1 / "app.py").read_text(encoding="utf-8"), "x = 2\n")
            self.assertTrue((run1 / "applied.patch").is_file())
            self.assertFalse((run1 / "worktree").exists())
            self.assertIn("worktree を片づけました", ok.stdout)

            # 2. 競合失敗系: 終了コード 2・applied.patch 未作成・worktree 残存
            repo2, run2 = setup_repo_and_run("conflict")
            (run2 / "worktree/app.py").write_text("x = 2\n", encoding="utf-8")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run2, cwd=repo2)
            (repo2 / "app.py").write_text("x = 999\n", encoding="utf-8")
            conflict = run(sys.executable, "-I", "-S", "-B", wt, "apply", run2, cwd=repo2, check=False)
            self.assertEqual(conflict.returncode, 2)
            self.assertFalse((run2 / "applied.patch").exists())
            self.assertTrue((run2 / "worktree").is_dir())

            # 3. 反映済み再試行系: 既に同内容が適用済みなら --reverse --check で検知し cleanup --discard を案内する
            repo3, run3 = setup_repo_and_run("already-applied")
            (run3 / "worktree/app.py").write_text("x = 3\n", encoding="utf-8")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run3, cwd=repo3)
            (repo3 / "app.py").write_text("x = 3\n", encoding="utf-8")
            already = run(sys.executable, "-I", "-S", "-B", wt, "apply", run3, cwd=repo3, check=False)
            self.assertEqual(already.returncode, 2)
            self.assertIn("すでに反映済み", already.stderr)
            self.assertIn("cleanup --discard", already.stderr)
            self.assertTrue((run3 / "worktree").is_dir())
            plain_clean = run(sys.executable, "-I", "-S", "-B", wt, "cleanup", run3, cwd=repo3, check=False)
            self.assertEqual(plain_clean.returncode, 2)
            run(sys.executable, "-I", "-S", "-B", wt, "cleanup", "--discard", run3, cwd=repo3)
            self.assertFalse((run3 / "worktree").exists())

            # 3b. 中断マーカー（applying）残留時、全反映済みなら安全に確定・片づけでき、部分反映・競合なら停止する
            repo3b, run3b = setup_repo_and_run("interrupted-double")
            (repo3b / "dup.txt").write_text("block\nblock\n", encoding="utf-8")
            run("git", "add", "dup.txt", cwd=repo3b)
            run("git", "commit", "-qm", "seed dup", cwd=repo3b)
            run3b = Path(
                run(
                    sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "antigravity",
                    "--cd", repo3b, cwd=repo3b,
                ).stdout.strip()
            )
            (run3b / "worktree/dup.txt").write_text("block\n", encoding="utf-8")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run3b, cwd=repo3b)
            (repo3b / "dup.txt").write_text("block\n", encoding="utf-8")
            (run3b / "applying").write_text("in_progress\n", encoding="utf-8")
            recovered = run(sys.executable, "-I", "-S", "-B", wt, "apply", run3b, cwd=repo3b, check=False)
            self.assertEqual(recovered.returncode, 0, recovered.stderr)
            self.assertTrue((run3b / "applied.patch").is_file())
            self.assertFalse((run3b / "worktree").exists())
            self.assertEqual((repo3b / "dup.txt").read_text(encoding="utf-8"), "block\n")

            # 3c. 未解決マージ競合（unmerged index）がある場合は apply を拒否する
            repo3c, run3c = setup_repo_and_run("unmerged-index")
            (run3c / "worktree/app.py").write_text("x = 9\n", encoding="utf-8")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run3c, cwd=repo3c)
            base_blob = run("git", "rev-parse", "HEAD:app.py", cwd=repo3c).stdout.strip()
            subprocess.run(
                ["git", "update-index", "--index-info"],
                cwd=repo3c,
                input=f"100644 {base_blob} 1\tconflict.txt\n100644 {base_blob} 2\tconflict.txt\n",
                text=True,
                check=True,
            )
            unmerged_res = run(sys.executable, "-I", "-S", "-B", wt, "apply", run3c, cwd=repo3c, check=False)
            self.assertEqual(unmerged_res.returncode, 2)
            self.assertIn("未解決のマージ競合", unmerged_res.stderr)

            # 4c. 自動片づけ前に ignore 対象ファイルや依存リンク置換が残っていれば worktree を保護する
            repo_ign = init_git_repo(root / "ignored-protect/project")
            (repo_ign / ".gitignore").write_text("*.local\nnode_modules/\n", encoding="utf-8")
            (repo_ign / "node_modules").mkdir()
            (repo_ign / "app.py").write_text("x = 1\n", encoding="utf-8")
            run("git", "add", ".gitignore", "app.py", cwd=repo_ign)
            run("git", "commit", "-qm", "seed ignore", cwd=repo_ign)
            run_ign = Path(
                run(
                    sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "claude-code",
                    "--cd", repo_ign, "--link-deps", cwd=repo_ign,
                ).stdout.strip()
            )
            (run_ign / "worktree/app.py").write_text("x = 77\n", encoding="utf-8")
            (run_ign / "worktree/secret.local").write_text("keep me\n", encoding="utf-8")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run_ign, cwd=repo_ign)
            ign_res = run(sys.executable, "-I", "-S", "-B", wt, "apply", run_ign, cwd=repo_ign, check=False)
            self.assertEqual(ign_res.returncode, 2)
            self.assertIn("ignore 対象ファイル", ign_res.stderr)
            self.assertEqual((repo_ign / "app.py").read_text(encoding="utf-8"), "x = 77\n")
            self.assertTrue((run_ign / "applied.patch").is_file())
            self.assertTrue((run_ign / "worktree/secret.local").is_file())
            plain_ign_clean = run(sys.executable, "-I", "-S", "-B", wt, "cleanup", run_ign, cwd=repo_ign, check=False)
            self.assertEqual(plain_ign_clean.returncode, 2)
            self.assertIn("ignore 対象ファイル", plain_ign_clean.stderr)
            self.assertTrue((run_ign / "worktree/secret.local").is_file())
            run(sys.executable, "-I", "-S", "-B", wt, "cleanup", "--discard", run_ign, cwd=repo_ign)
            self.assertFalse((run_ign / "worktree").exists())

            # 依存リンクを実ディレクトリへ置き換えた場合も自動片づけ・通常 cleanup を拒否する
            run_rep = Path(
                run(
                    sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "claude-code",
                    "--cd", repo_ign, "--link-deps", cwd=repo_ign,
                ).stdout.strip()
            )
            (run_rep / "worktree/node_modules").unlink()
            (run_rep / "worktree/node_modules").mkdir()
            (run_rep / "worktree/node_modules/real.txt").write_text("replaced\n", encoding="utf-8")
            (run_rep / "worktree/app.py").write_text("x = 88\n", encoding="utf-8")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run_rep, cwd=repo_ign)
            rep_res = run(sys.executable, "-I", "-S", "-B", wt, "apply", run_rep, cwd=repo_ign, check=False)
            self.assertEqual(rep_res.returncode, 2)
            self.assertIn("依存リンクが実体へ置き換わっています", rep_res.stderr)
            self.assertTrue((run_rep / "worktree/node_modules/real.txt").is_file())
            plain_rep_clean = run(sys.executable, "-I", "-S", "-B", wt, "cleanup", run_rep, cwd=repo_ign, check=False)
            self.assertEqual(plain_rep_clean.returncode, 2)
            self.assertTrue((run_rep / "worktree/node_modules/real.txt").is_file())
            run(sys.executable, "-I", "-S", "-B", wt, "cleanup", "--discard", run_rep, cwd=repo_ign)
            self.assertFalse((run_rep / "worktree").exists())

            # 4. 反映後追加編集の保護系: 削除直前の再照合で追加編集を検知し worktree を保護
            repo4, run4 = setup_repo_and_run("post-edit")
            (run4 / "worktree/app.py").write_text("x = 4\n", encoding="utf-8")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run4, cwd=repo4)
            post_edit_script = (
                "import sys\n"
                "from pathlib import Path\n"
                "sys.path.insert(0, str(Path(sys.argv[1]).parent))\n"
                "import worktree\n"
                "orig_apply_patch = worktree.apply_patch\n"
                "target_run = Path(sys.argv[2])\n"
                "def hooked_apply_patch(repo, patch, run=None):\n"
                "    orig_apply_patch(repo, patch, run=run)\n"
                "    (target_run / 'worktree/extra.py').write_text('extra = 1\\n')\n"
                "worktree.apply_patch = hooked_apply_patch\n"
                "sys.argv = ['worktree.py', 'apply', sys.argv[2]]\n"
                "raise SystemExit(worktree.main())\n"
            )
            post_edit = run(sys.executable, "-I", "-S", "-B", "-c", post_edit_script, wt, run4, cwd=repo4, check=False)
            self.assertEqual(post_edit.returncode, 2)
            self.assertIn("反映後に worktree の内容が変わりました", post_edit.stderr)
            self.assertIn("worktree.py diff", post_edit.stderr)
            self.assertNotIn("差分は反映済みですが worktree の片づけに失敗しました", post_edit.stderr)
            self.assertEqual((repo4 / "app.py").read_text(encoding="utf-8"), "x = 4\n")
            self.assertTrue((run4 / "applied.patch").is_file())
            self.assertEqual((run4 / "worktree/extra.py").read_text(encoding="utf-8"), "extra = 1\n")

            # 4b. --link-deps 付き apply の正常系（シンボリックリンク解除→worktree 削除）
            repo_deps = init_git_repo(root / "link-deps-cleanup/project")
            (repo_deps / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
            (repo_deps / "node_modules").mkdir()
            (repo_deps / "node_modules/pkg.txt").write_text("dep\n", encoding="utf-8")
            (repo_deps / "app.py").write_text("x = 1\n", encoding="utf-8")
            run("git", "add", ".gitignore", "app.py", cwd=repo_deps)
            run("git", "commit", "-qm", "seed deps", cwd=repo_deps)
            run_deps = Path(
                run(
                    sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "claude-code",
                    "--cd", repo_deps, "--link-deps", cwd=repo_deps,
                ).stdout.strip()
            )
            self.assertTrue((run_deps / "worktree/node_modules").is_symlink())
            (run_deps / "worktree/app.py").write_text("x = 42\n", encoding="utf-8")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run_deps, cwd=repo_deps)
            deps_ok = run(sys.executable, "-I", "-S", "-B", wt, "apply", run_deps, cwd=repo_deps)
            self.assertEqual((repo_deps / "app.py").read_text(encoding="utf-8"), "x = 42\n")
            self.assertFalse((run_deps / "worktree").exists())
            self.assertTrue((repo_deps / "node_modules/pkg.txt").is_file())
            self.assertIn("worktree を片づけました", deps_ok.stdout)

            # 5. 片づけ失敗→復旧系: git worktree lock 下での失敗案内・再 apply 拒否・unlock 後の単体 cleanup 成功
            repo5, run5 = setup_repo_and_run("locked-cleanup")
            (run5 / "worktree/app.py").write_text("x = 5\n", encoding="utf-8")
            run(sys.executable, "-I", "-S", "-B", wt, "diff", run5, cwd=repo5)
            run("git", "worktree", "lock", run5 / "worktree", cwd=repo5)
            locked_res = run(sys.executable, "-I", "-S", "-B", wt, "apply", run5, cwd=repo5, check=False)
            self.assertEqual(locked_res.returncode, 2)
            self.assertIn("差分は反映済みですが worktree の片づけに失敗しました", locked_res.stderr)
            self.assertIn("worktree.py cleanup", locked_res.stderr)
            self.assertIn("--discard", locked_res.stderr)
            self.assertIn("locked", locked_res.stderr)
            self.assertEqual((repo5 / "app.py").read_text(encoding="utf-8"), "x = 5\n")
            self.assertTrue((run5 / "applied.patch").is_file())
            self.assertTrue((run5 / "worktree").is_dir())

            reapply = run(sys.executable, "-I", "-S", "-B", wt, "apply", run5, cwd=repo5, check=False)
            self.assertEqual(reapply.returncode, 2)
            self.assertIn("反映済みです", reapply.stderr)

            run("git", "worktree", "unlock", run5 / "worktree", cwd=repo5)
            recovered = run(sys.executable, "-I", "-S", "-B", wt, "cleanup", run5, cwd=repo5)
            self.assertIn("worktree を片づけました", recovered.stdout)
            self.assertFalse((run5 / "worktree").exists())

    def test_worktree_diff_stat_and_default_output_compat(self):
        with TemporaryDirectory(prefix="worktree-diff-stat-") as temp:
            root = Path(temp)
            repo = init_git_repo(root / "project")
            (repo / ".gitignore").write_text("node_modules/\n", encoding="utf-8")
            (repo / "node_modules").mkdir()
            (repo / "node_modules/pkg.txt").write_text("dep\n", encoding="utf-8")
            (repo / "app.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
            (repo / "old_name.py").write_text("VALUE = 1\n", encoding="utf-8")
            (repo / "remove_me.py").write_text("DEAD = True\n", encoding="utf-8")
            run("git", "add", ".gitignore", "app.py", "old_name.py", "remove_me.py", cwd=repo)
            run("git", "commit", "-qm", "seed", cwd=repo)

            wt = self._setup_worktree_script(root)
            wt_run = Path(
                run(
                    sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "codex",
                    "--cd", repo, "--link-deps", cwd=repo,
                ).stdout.strip()
            )
            expected_patch_path = str(wt_run / "diff.patch")

            # 1) 変更なし時は --stat 指定・省略とも 1 行で diff.patch パスのみを出力する
            empty_default = run(sys.executable, "-I", "-S", "-B", wt, "diff", wt_run, cwd=repo)
            self.assertEqual(empty_default.stdout.splitlines(), [expected_patch_path])
            empty_stat = run(sys.executable, "-I", "-S", "-B", wt, "diff", "--stat", wt_run, cwd=repo)
            self.assertEqual(empty_stat.stdout.splitlines(), [expected_patch_path])

            # 2) 変更あり: 編集・新規・改名・削除を作成
            (wt_run / "worktree/app.py").write_text("x = 10\ny = 2\nz = 3\n", encoding="utf-8")
            (wt_run / "worktree/added.py").write_text("NEW = 1\n", encoding="utf-8")
            (wt_run / "worktree/old_name.py").rename(wt_run / "worktree/new_name.py")
            (wt_run / "worktree/remove_me.py").unlink()

            # 既定（--stat 省略）は従来どおり 1 行で diff.patch パスのみを出力する
            default_res = run(sys.executable, "-I", "-S", "-B", wt, "diff", wt_run, cwd=repo)
            self.assertEqual(default_res.stdout.splitlines(), [expected_patch_path])
            patch_bytes = (wt_run / "diff.patch").read_bytes()

            # --stat 指定時は 1 行目が diff.patch パスで、続いて git diff --stat 相当のサマリーを出す
            for stat_args in (("diff", "--stat", wt_run), ("diff", wt_run, "--stat")):
                with self.subTest(stat_args=stat_args):
                    stat_res = run(sys.executable, "-I", "-S", "-B", wt, *stat_args, cwd=repo)
                    lines = stat_res.stdout.splitlines()
                    self.assertEqual(lines[0], expected_patch_path)
                    self.assertGreater(len(lines), 2)
                    summary = "\n".join(lines[1:])
                    self.assertIn("app.py", summary)
                    self.assertIn("added.py", summary)
                    self.assertIn("remove_me.py", summary)
                    self.assertIn("old_name.py => new_name.py", summary)
                    self.assertIn("4 files changed", summary)
                    self.assertNotIn("node_modules", summary)
                    # diff.patch の中身自体は --stat 指定時でも純粋な unified diff のまま
                    self.assertEqual((wt_run / "diff.patch").read_bytes(), patch_bytes)

            # diff --stat 後もそのまま apply -> 自動 cleanup が通る
            apply_res = run(sys.executable, "-I", "-S", "-B", wt, "apply", wt_run, cwd=repo)
            self.assertIn("worktree を片づけました", apply_res.stdout)
            self.assertFalse((wt_run / "worktree").exists())
            self.assertEqual((repo / "app.py").read_text(encoding="utf-8"), "x = 10\ny = 2\nz = 3\n")
            self.assertEqual((repo / "new_name.py").read_text(encoding="utf-8"), "VALUE = 1\n")
            self.assertEqual((repo / "added.py").read_text(encoding="utf-8"), "NEW = 1\n")
            self.assertFalse((repo / "old_name.py").exists())
            self.assertFalse((repo / "remove_me.py").exists())

            # --stat は diff 専用（apply / cleanup では拒否される）
            self.assertEqual(run(sys.executable, "-I", "-S", "-B", wt, "apply", "--stat", wt_run, cwd=repo, check=False).returncode, 2)
            self.assertEqual(run(sys.executable, "-I", "-S", "-B", wt, "cleanup", "--stat", wt_run, cwd=repo, check=False).returncode, 2)

    def test_claude_prepare_verifies_guard_and_agent_identity(self):
        with TemporaryDirectory(prefix="worktree-claude-guard-") as temp:
            root = Path(temp)
            repo = init_git_repo(root / "project")
            (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
            run("git", "add", "app.py", cwd=repo)
            run("git", "commit", "-qm", "seed", cwd=repo)

            wt = self._setup_worktree_script(root)
            skills = wt.parents[1]
            agent_src = skills / "dist/claude-code/agents/haiku-implementer.md"
            guard_src = skills / "dist/claude-code/skills/delegate-implementation/scripts/guard.sh"
            agent_src.parent.mkdir(parents=True, exist_ok=True)
            guard_src.parent.mkdir(parents=True, exist_ok=True)
            agent_src.write_text("---\nname: haiku-implementer\n---\n", encoding="utf-8")
            guard_src.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")

            claude_cfg = root / "claude-cfg"
            (claude_cfg / "agents").mkdir(parents=True)
            (claude_cfg / "skills").mkdir(parents=True)
            env = {**os.environ, "CLAUDE_CONFIG_DIR": str(claude_cfg)}

            # 1. guard.sh の導入リンクが無い場合は拒否される
            no_guard_link = run(sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "claude-code", "--cd", repo, cwd=repo, env=env, check=False)
            self.assertEqual(no_guard_link.returncode, 2)
            self.assertIn("guard.sh", no_guard_link.stderr)

            # guard.sh を含むスキルディレクトリをリンクする
            (claude_cfg / "skills/delegate-implementation").symlink_to(
                skills / "dist/claude-code/skills/delegate-implementation"
            )

            # 2. haiku-implementer.md 未リンク時は拒否される
            missing = run(sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "claude-code", "--cd", repo, cwd=repo, env=env, check=False)
            self.assertEqual(missing.returncode, 2)
            self.assertIn("haiku-implementer.md", missing.stderr)

            # 3. 管理外の同名実ファイルがある場合は拒否される
            installed = claude_cfg / "agents/haiku-implementer.md"
            installed.write_text("unmanaged agent\n", encoding="utf-8")
            unmanaged = run(sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "claude-code", "--cd", repo, cwd=repo, env=env, check=False)
            self.assertEqual(unmanaged.returncode, 2)
            self.assertIn("一致していません", unmanaged.stderr)

            # 4. 別 checkout の実ファイルを指すリンクは拒否される
            other_agent = root / "other-checkout-agent.md"
            other_agent.write_text("---\nname: haiku-implementer\n---\n", encoding="utf-8")
            installed.unlink()
            installed.symlink_to(other_agent)
            other_link = run(sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "claude-code", "--cd", repo, cwd=repo, env=env, check=False)
            self.assertEqual(other_link.returncode, 2)
            self.assertIn("一致していません", other_link.stderr)

            # 5. 配布元への正しいリンクなら通過する
            installed.unlink()
            installed.symlink_to(agent_src)
            ok = run(sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "claude-code", "--cd", repo, cwd=repo, env=env)
            wt_run = Path(ok.stdout.strip())
            self.assertTrue((wt_run / "worktree").is_dir())
            run(sys.executable, "-I", "-S", "-B", wt, "cleanup", "--discard", wt_run, cwd=repo, env=env)

            # 6. プロジェクト側に管理外の同名エージェントがある場合は拒否される
            proj_agent = repo / ".claude/agents/haiku-implementer.md"
            proj_agent.parent.mkdir(parents=True, exist_ok=True)
            proj_agent.write_text("project override\n", encoding="utf-8")
            proj_override = run(sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "claude-code", "--cd", repo, cwd=repo, env=env, check=False)
            self.assertEqual(proj_override.returncode, 2)
            self.assertIn("プロジェクト側", proj_override.stderr)
            proj_agent.unlink()

            # 7. 配布元の guard.sh が欠損している場合は拒否される
            guard_src.unlink()
            no_guard = run(sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "claude-code", "--cd", repo, cwd=repo, env=env, check=False)
            self.assertEqual(no_guard.returncode, 2)
            self.assertIn("guard.sh", no_guard.stderr)

            # 8. 配布元の haiku-implementer.md が欠損している場合はフェイルオープンせず拒否される
            guard_src.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
            agent_src.unlink()
            no_agent_src = run(sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "claude-code", "--cd", repo, cwd=repo, env=env, check=False)
            self.assertEqual(no_agent_src.returncode, 2)
            self.assertIn("配布元の haiku-implementer.md", no_agent_src.stderr)

    def test_cross_product_worktree_rejection_and_direct_recovery(self):
        with TemporaryDirectory(prefix="worktree-cross-prod-") as temp:
            root = Path(temp)
            repo = init_git_repo(root / "project")
            (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
            run("git", "add", "app.py", cwd=repo)
            run("git", "commit", "-qm", "seed", cwd=repo)

            wt = self._setup_worktree_script(root)
            prep = run(sys.executable, "-I", "-S", "-B", wt, "prepare", "--product", "opencode", "--cd", repo, cwd=repo)
            wt_run = Path(prep.stdout.strip())
            (wt_run / "worktree/app.py").write_text("x = 2\n", encoding="utf-8")

            # 別製品の AGENT_SKILLS_PRODUCT からは diff/apply/cleanup を拒否する
            cross_env = {**os.environ, "AGENT_SKILLS_PRODUCT": "codex"}
            for subcmd in (("diff", wt_run), ("apply", wt_run), ("cleanup", wt_run, "--discard")):
                rejected = run(sys.executable, "-I", "-S", "-B", wt, *subcmd, cwd=repo, env=cross_env, check=False)
                self.assertEqual(rejected.returncode, 2)
                self.assertIn("対象製品", rejected.stderr)

            # AGENT_SKILLS_PRODUCT 未設定の直接実行なら旧 opencode worktree を回収・反映・片づけできる
            direct_env = {k: v for k, v in os.environ.items() if k != "AGENT_SKILLS_PRODUCT"}
            diff_res = run(sys.executable, "-I", "-S", "-B", wt, "diff", wt_run, cwd=repo, env=direct_env)
            self.assertTrue(Path(diff_res.stdout.strip()).is_file())
            run(sys.executable, "-I", "-S", "-B", wt, "apply", wt_run, cwd=repo, env=direct_env)
            self.assertEqual((repo / "app.py").read_text(encoding="utf-8"), "x = 2\n")
            self.assertFalse((wt_run / "worktree").exists())


if __name__ == "__main__":
    unittest.main()
