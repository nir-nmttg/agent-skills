#!/usr/bin/env python3
"""OpenCode サポート（T3 固定・単体既定 root と外部 CLI 自動切替・配布物・リンク・診断・delegate.py）の結合テスト。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import tomllib
import unittest

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))
from _helpers import (
    REPO_ROOT,
    clean_git_env,
    init_git_repo,
    isolated_sys_modules,
    load_script_module,
    run_cmd,
    setup_review_checkout,
    write_executable,
)


class OpenCodeSupportTests(unittest.TestCase):
    def test_dist_opencode_frontmatter_agent_and_role_policy_sync(self) -> None:
        dist_oc = REPO_ROOT / "dist/opencode"
        self.assertTrue((dist_oc / "files.txt").is_file())
        skills_dir = dist_oc / "skills"
        skill_mds = sorted(skills_dir.glob("*/SKILL.md"))
        self.assertEqual(len(skill_mds), 21)

        manual_count = 0
        auto_count = 0
        for skill_md in skill_mds:
            text = skill_md.read_text(encoding="utf-8")
            parts = text.split("---\n", 2)
            self.assertEqual(len(parts), 3, str(skill_md))
            fm = parts[1]
            defn_text = (REPO_ROOT / "skills" / skill_md.parent.name / "definition.md").read_text(encoding="utf-8")
            defn_meta = tomllib.loads(defn_text.split("+++\n", 2)[1])
            if defn_meta["invocation"] == "manual":
                manual_count += 1
                self.assertIn("disable-model-invocation: true\n", fm)
                self.assertIn('metadata:\n  "opencode/autoinvoke": false\n', fm)
            else:
                auto_count += 1
                self.assertNotIn("disable-model-invocation", fm)
                self.assertNotIn("opencode/autoinvoke", fm)
            # 特定ローカルモデル名や個別プロバイダモデル名のハードコード禁止
            self.assertNotIn("ollama/", text.lower())
        self.assertEqual((manual_count, auto_count), (15, 6))

        # エージェントは followup-reviewer.md 1 体のみ・model 未設定・読み取り専用 permissions（順序検証付き）
        agents = sorted((dist_oc / "agents").glob("*"))
        self.assertEqual([p.name for p in agents], ["followup-reviewer.md"])
        agent_text = agents[0].read_text(encoding="utf-8")
        self.assertNotIn("ollama/", agent_text.lower())
        agent_fm = agent_text.split("---\n", 2)[1]
        self.assertIn("name: followup-reviewer\n", agent_fm)
        self.assertIn("mode: subagent\n", agent_fm)
        self.assertNotIn("model:", agent_fm)
        deny_pos = agent_fm.index('action: "*"')
        for allowed_action in ("action: read", "action: glob", "action: grep"):
            self.assertGreater(agent_fm.index(allowed_action), deny_pos)
        self.assertEqual(agent_fm.count("effect: allow"), 3)
        self.assertEqual(agent_fm.count("effect: deny"), 1)

        # delegate.py の役割モデル定義と targets/agent-policies.toml の完全一致検査
        policies = tomllib.loads((REPO_ROOT / "targets/agent-policies.toml").read_text(encoding="utf-8"))["roles"]
        with isolated_sys_modules(
            ("safe_env", "agy_client", "review_providers", "git_state", "worktree", "delegate_mod"),
            REPO_ROOT / "scripts",
        ):
            delegate_mod = load_script_module("delegate_mod", REPO_ROOT / "scripts/delegate.py")
            roles = delegate_mod.DELEGATE_ROLES
        self.assertEqual(
            roles["explore"],
            (
                "codex",
                policies["delegate-codebase-exploration"]["codex"]["model"],
                policies["delegate-codebase-exploration"]["codex"]["effort"],
            ),
        )
        self.assertEqual(
            roles["implement"],
            (
                "codex",
                policies["delegate-implementation"]["codex"]["model"],
                policies["delegate-implementation"]["codex"]["effort"],
            ),
        )
        self.assertEqual(
            roles["check"],
            (
                "codex",
                policies["delegate-automated-checks"]["codex"]["model"],
                policies["delegate-automated-checks"]["codex"]["effort"],
            ),
        )

    def test_t3_fixed_tier_across_review_and_magi_and_xdg_relative_ignore(self) -> None:
        with isolated_sys_modules(
            ("safe_env", "dist_catalog", "agy_client", "review_config", "review_providers", "review_engine", "git_state", "magi_mod"),
            REPO_ROOT / "scripts",
        ):
            import dist_catalog
            import review_providers
            magi_mod = load_script_module("magi_mod", REPO_ROOT / "scripts/magi.py")

            # XDG_CONFIG_HOME の相対パス無視（Python / Bash 一致）
            old_env = os.environ.copy()
            try:
                os.environ["HOME"] = "/Users/demo"
                os.environ["XDG_CONFIG_HOME"] = "relative/config"
                self.assertEqual(
                    dist_catalog.resolve_destination("XDG_CONFIG_HOME", ".config", "opencode/skills"),
                    Path("/Users/demo/.config/opencode/skills"),
                )
                os.environ["XDG_CONFIG_HOME"] = "/abs/xdg"
                self.assertEqual(
                    dist_catalog.resolve_destination("XDG_CONFIG_HOME", ".config", "opencode/skills"),
                    Path("/abs/xdg/opencode/skills"),
                )
            finally:
                os.environ.clear()
                os.environ.update(old_env)

            # bash dist_destination の相対 XDG_CONFIG_HOME 無視確認
            bash_rel = run_cmd(
                "bash",
                "-c",
                f'source "{REPO_ROOT / "scripts/dist-common.sh"}" && HOME=/Users/demo XDG_CONFIG_HOME=rel/cfg dist_destination XDG_CONFIG_HOME .config opencode/skills',
            )
            self.assertEqual(bash_rel.stdout, "/Users/demo/.config/opencode/skills")

            # 推論レベル省略 / 全 6 段階 / 別名 / 任意の root_model で常に T3 固定
            self.assertEqual(review_providers.resolve_requested_effort("opencode", None), "high")
            self.assertEqual(review_providers.resolve_requested_effort("opencode", "auto"), "high")
            with self.assertRaises(ValueError):
                review_providers.resolve_requested_effort("opencode", "unknown_level")

            for root_model in (None, "ollama/local-orchestrator-a:latest", "ollama/local-orchestrator-b:32b", "claude-opus-5-6", "gemini-4-carbon"):
                for raw_eff in (*review_providers.EFFORTS, "extra"):
                    norm = review_providers.resolve_requested_effort("opencode", raw_eff)
                    assert norm is not None
                    for rev in ("astra", "opus", "neon"):
                        planned = review_providers.plan_reviewer_target(rev, "opencode", norm, root_model=root_model)
                        self.assertEqual(planned.provider, {"astra": "codex", "opus": "claude", "neon": "agy"}[rev])
                        self.assertEqual(planned.root_family, "opencode")
                        self.assertEqual(planned.effort_tier, "T3")
                        self.assertEqual(planned.target.effort, "high")

                    # MAGI deep profile (Carbon -> medium at T3, Fable -> high at T3)
                    carbon_plan = review_providers.plan_reviewer_target(
                        "carbon", "opencode", norm, root_model=root_model, policy=magi_mod.MAGI_PROVIDER_POLICY
                    )
                    fable_plan = review_providers.plan_reviewer_target(
                        "fable", "opencode", norm, root_model=root_model, policy=magi_mod.MAGI_PROVIDER_POLICY
                    )
                    self.assertEqual((carbon_plan.effort_tier, carbon_plan.target.effort), ("T3", "medium"))
                    self.assertEqual((fable_plan.effort_tier, fable_plan.target.effort), ("T3", "high"))

    def test_review_config_root_default_auto_switch_and_followup_record(self) -> None:
        with tempfile.TemporaryDirectory(prefix="oc-review-cfg-") as td:
            base = Path(td)
            home = base / "home"
            fake_bin = base / "bin"
            fake_bin.mkdir(parents=True)
            skills_root = base / "skills-root"
            scripts_dir = setup_review_checkout(skills_root, extra=("omni_review.py",))
            project = init_git_repo(base / "project", env=clean_git_env(home))
            (project / "app.py").write_text("x = 1\n", encoding="utf-8")
            run_cmd("git", "add", "app.py", cwd=project, env=clean_git_env(home))
            run_cmd("git", "commit", "-q", "-m", "add app", cwd=project, env=clean_git_env(home))
            (project / "app.py").write_text("x = 2\n", encoding="utf-8")

            env = clean_git_env(home)
            env["PATH"] = f"{fake_bin}{os.pathsep}{env.get('PATH', '')}"

            req_file = base / "req.md"
            req_file.write_text("# 要件\n- x を 2 に更新\n", encoding="utf-8")
            ans_file = base / "followup-answer.md"
            ans_file.write_text("すべての指摘が解決されています。\n", encoding="utf-8")

            # 1. 未設定時の show は単体既定 ["root"]、review exec changes も root 単独で準備完了して record できる
            show_res = run_cmd(sys.executable, "-B", scripts_dir / "omni_review.py", "show", "--product", "opencode", env=env)
            self.assertEqual(json.loads(show_res.stdout), {"version": 1, "changes": ["root"]})

            solo_exec = run_cmd(
                sys.executable, "-B", scripts_dir / "review.py",
                "exec", "changes", "solo-default", "--product", "opencode",
                "--requirements-file", req_file, "--cd", project, "--uncommitted",
                "--root-model", "ollama/local-model",
                env=env,
            )
            self.assertIn("ネイティブ担当（root）", solo_exec.stdout)
            solo_dir = Path(
                next(line for line in solo_exec.stdout.splitlines() if line.startswith("実行フォルダ: "))
                .split(": ", 1)[1]
                .strip()
            )
            self.assertEqual(json.loads((solo_dir / "run.json").read_text(encoding="utf-8"))["reviewers"], ["root"])
            # exec 時に指定した --root-model が record（--model 省略）に引き継がれる
            solo_rec = run_cmd(
                sys.executable, "-B", scripts_dir / "review.py",
                "record", solo_dir, "root", "--answer-file", ans_file,
                env={**env, "AGENT_SKILLS_PRODUCT": "opencode"},
            )
            self.assertIn("completed", solo_rec.stdout)
            solo_row = json.loads((solo_dir / "status.json").read_text(encoding="utf-8"))["results"][0]
            self.assertEqual(solo_row["reviewer"], "root")
            self.assertEqual(solo_row["model"], "ollama/local-model")
            self.assertEqual(solo_row["effort_tier"], "T3")

            # 1b. root 単独の明示指定（save --changes root / --team root）は許可され、外部 CLI との混在は拒否される
            save_root = run_cmd(
                sys.executable, "-B", scripts_dir / "omni_review.py",
                "save", "--product", "opencode", "--changes", "root",
                env=env,
            )
            self.assertEqual(json.loads(save_root.stdout), {"version": 1, "changes": ["root"]})
            team_root = run_cmd(
                sys.executable, "-B", scripts_dir / "review.py",
                "new-run", "changes", "explicit-root", "--product", "opencode",
                "--team", "root",
                env=env,
            )
            self.assertEqual(
                json.loads((Path(team_root.stdout.strip()) / "run.json").read_text(encoding="utf-8"))["reviewers"],
                ["root"],
            )
            mix_save = run_cmd(
                sys.executable, "-B", scripts_dir / "omni_review.py",
                "save", "--product", "opencode", "--changes", "root", "astra",
                env=env, check=False,
            )
            self.assertEqual(mix_save.returncode, 2)
            mix_team = run_cmd(
                sys.executable, "-B", scripts_dir / "review.py",
                "new-run", "changes", "bad-mix", "--product", "opencode",
                "--team", "root", "--team", "astra",
                env=env, check=False,
            )
            self.assertNotEqual(mix_team.returncode, 0)

            # 2. 全外部 CLI 未導入時の auto はエラーにならず単体既定 ["root"] へ戻し、設定ファイルを削除（未作成維持）する
            empty_path_env = {**env, "PATH": str(fake_bin)}
            auto_zero = run_cmd(
                sys.executable, "-B", scripts_dir / "omni_review.py",
                "auto", "--product", "opencode",
                env=empty_path_env,
            )
            self.assertEqual(json.loads(auto_zero.stdout), {"version": 1, "changes": ["root"]})
            self.assertIn("単体既定の root（Root 同モデル 1 体）", auto_zero.stderr)
            cfg_file = home / ".config/agent-skills/reviews/opencode.json"
            self.assertFalse(cfg_file.exists())

            # 3. codex のみログイン済みのモックを用意すると auto で外部 CLI のみ（astra）へ切り替わる（root は混ぜない）
            write_executable(
                fake_bin / "codex",
                '#!/bin/sh\nif [ "$1" = "login" ] && [ "$2" = "status" ]; then echo "Logged in using ChatGPT"; exit 0; fi\nexit 1\n',
            )
            write_executable(
                fake_bin / "claude",
                '#!/bin/sh\nif [ "$1" = "auth" ] && [ "$2" = "status" ]; then echo \'{"loggedIn":false}\'; exit 1; fi\nexit 1\n',
            )
            auto_one = run_cmd(
                sys.executable, "-B", scripts_dir / "omni_review.py",
                "auto", "--product", "opencode",
                env=empty_path_env,
            )
            self.assertEqual(json.loads(auto_one.stdout), {"version": 1, "changes": ["astra"]})
            self.assertTrue(cfg_file.is_file())

            # 3b. --prepare-only でも不正な --effort は拒否される
            bad_eff = run_cmd(
                sys.executable, "-B", scripts_dir / "review.py",
                "exec", "changes", "bad-eff", "--product", "opencode",
                "--requirements-file", req_file,
                "--cd", project, "--uncommitted", "--effort", "invalid_effort", "--prepare-only",
                env=env, check=False,
            )
            self.assertNotEqual(bad_eff.returncode, 0)
            self.assertIn("推論レベル", bad_eff.stderr)

            # 4. 初回完了後の --followup で root (followup-reviewer) を --effort 省略で記録でき、他製品環境からは拒否される
            prep_first = run_cmd(
                sys.executable, "-B", scripts_dir / "review.py",
                "exec", "changes", "first", "--product", "opencode",
                "--requirements-file", req_file, "--cd", project, "--uncommitted", "--prepare-only",
                env=env,
            )
            first_dir = Path(
                next(line for line in prep_first.stdout.splitlines() if line.startswith("実行フォルダ: "))
                .split(": ", 1)[1]
                .strip()
            )
            self.assertEqual(json.loads((first_dir / "run.json").read_text(encoding="utf-8"))["reviewers"], ["astra"])

            # 他製品 AGENT_SKILLS_PRODUCT=antigravity から opencode の run_dir を操作しようとすると拒否される
            cross_fail = run_cmd(
                sys.executable, "-B", scripts_dir / "review.py",
                "run", first_dir, "--effort", "medium",
                env={**env, "AGENT_SKILLS_PRODUCT": "antigravity"},
                check=False,
            )
            self.assertNotEqual(cross_fail.returncode, 0)
            self.assertIn("製品が一致しません", cross_fail.stderr)

            fixes_file = base / "fixes.md"
            fixes_file.write_text("# 修正\n- 指摘反映\n", encoding="utf-8")
            prep_fu = run_cmd(
                sys.executable, "-B", scripts_dir / "review.py",
                "exec", "changes", "fu", "--product", "opencode",
                "--followup", first_dir, "--fixes-file", fixes_file,
                "--cd", project, "--uncommitted", "--prepare-only",
                env=env,
            )
            fu_dir = Path(
                next(line for line in prep_fu.stdout.splitlines() if line.startswith("実行フォルダ: "))
                .split(": ", 1)[1]
                .strip()
            )
            rec_res = run_cmd(
                sys.executable, "-B", scripts_dir / "review.py",
                "record", fu_dir, "root", "--answer-file", ans_file, "--model", "ollama/local-model",
                env={**env, "AGENT_SKILLS_PRODUCT": "opencode"},
            )
            self.assertIn("completed", rec_res.stdout)
            fu_status = json.loads((fu_dir / "status.json").read_text(encoding="utf-8"))
            row = fu_status["results"][0]
            self.assertEqual(row["reviewer"], "root")
            self.assertEqual(row["root_family"], "opencode")
            self.assertEqual(row["effort_tier"], "T3")
            self.assertEqual(row["model"], "ollama/local-model")

            # 5. 全外部 CLI が未ログインに戻った状態で明示 auto を実行すると、既存の外部設定ファイルを削除して単体既定 ["root"] へ戻る
            (fake_bin / "codex").unlink()
            auto_fallback = run_cmd(
                sys.executable, "-B", scripts_dir / "omni_review.py",
                "auto", "--product", "opencode",
                env=empty_path_env,
            )
            self.assertEqual(json.loads(auto_fallback.stdout), {"version": 1, "changes": ["root"]})
            self.assertFalse(cfg_file.exists())

            # 6. save 後に reset でも設定ファイルが消え、単体既定 ["root"] に戻る
            run_cmd(
                sys.executable, "-B", scripts_dir / "omni_review.py",
                "save", "--product", "opencode", "--changes", "astra",
                env=empty_path_env,
            )
            self.assertTrue(cfg_file.is_file())
            reset_res = run_cmd(
                sys.executable, "-B", scripts_dir / "omni_review.py",
                "reset", "--product", "opencode",
                env=empty_path_env,
            )
            self.assertEqual(json.loads(reset_res.stdout), {"version": 1, "changes": ["root"]})
            self.assertFalse(cfg_file.exists())

    def test_delegate_explore_implement_and_check_end_to_end_with_stubs(self) -> None:
        with tempfile.TemporaryDirectory(prefix="oc-delegate-") as td:
            base = Path(td)
            home = base / "home"
            fake_bin = base / "bin"
            fake_bin.mkdir(parents=True)
            skills_root = base / "skills-root"
            scripts_dir = setup_review_checkout(skills_root, extra=("worktree.py", "delegate.py"))

            git_env = clean_git_env(home)
            project = init_git_repo(base / "project", env=git_env)
            (project / "AGENTS.md").write_text("Follow project rules.\n", encoding="utf-8")
            (project / "calc.py").write_text("def mul(a, b):\n    return a + b\n", encoding="utf-8")
            run_cmd("git", "add", "AGENTS.md", "calc.py", cwd=project, env=git_env)
            run_cmd("git", "commit", "-q", "-m", "init project", cwd=project, env=git_env)

            # モック codex CLI（探索・実装・検査すべて）
            write_executable(
                fake_bin / "codex",
                """#!/usr/bin/env python3
import json, os, pathlib, sys
argv = sys.argv[1:]
if argv[:2] == ["login", "status"]:
    print("Logged in using ChatGPT")
    sys.exit(0)
assert argv[0] == "exec"
cd_dir = pathlib.Path(argv[argv.index("--cd") + 1])
sandbox = argv[argv.index("--sandbox") + 1]
model = argv[argv.index("--model") + 1]
assert model == "gpt-6-luna"
assert 'model_reasoning_effort="max"' in argv
assert "model_context_window=1000000" in argv
out_msg = pathlib.Path(argv[argv.index("--output-last-message") + 1])
prompt_text = sys.stdin.read()
explore_violation = False

if "# コードベース調査の依頼" in prompt_text:
    assert sandbox == "read-only"
    explore_violation = "TRIGGER_VIOLATION" in prompt_text
    out_msg.write_text("結論: calc.py:1 に mul があります。\\n", encoding="utf-8")
elif "DO_IMPLEMENT" in prompt_text:
    assert sandbox == "workspace-write"
    assert "<project-instructions>" in prompt_text
    # サブディレクトリ内からも git が機能することを確認（GIT_CEILING_DIRECTORIES=wt_dir.parent）
    import subprocess
    sub = cd_dir / "subpkg"
    sub.mkdir(exist_ok=True)
    top = subprocess.check_output(["git", "rev-parse", "--show-toplevel"], cwd=str(sub), text=True).strip()
    assert pathlib.Path(top).resolve() == cd_dir.resolve(), (top, cd_dir)
    (cd_dir / "calc.py").write_text("def mul(a, b):\\n    return a * b\\n", encoding="utf-8")
    out_msg.write_text("calc.py の mul を修正しました。\\n", encoding="utf-8")
elif "DO_FOLLOWUP_IMPL" in prompt_text:
    (cd_dir / "calc.py").write_text("def mul(a, b):\\n    return int(a) * int(b)\\n", encoding="utf-8")
    out_msg.write_text("型変換を追加しました。\\n", encoding="utf-8")
elif "DO_UNEXPECTED_EDIT" in prompt_text:
    (cd_dir / " stray.tmp").write_text("oops\\n", encoding="utf-8")
    out_msg.write_text("検査完了（副作用あり）\\n", encoding="utf-8")
else:
    out_msg.write_text(f"検査完了 (sandbox={sandbox})\\n", encoding="utf-8")

print(json.dumps({"type": "thread.started", "model": "gpt-6-luna"}))
if explore_violation:
    print(json.dumps({"type": "item.completed", "item": {"type": "file_change", "changes": []}}))
else:
    print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "ok"}}))
print(json.dumps({"type": "turn.completed", "model": "gpt-6-luna"}))
""",
            )

            env = {**git_env, "PATH": f"{fake_bin}{os.pathsep}{git_env.get('PATH', '')}"}
            delegate_py = scripts_dir / "delegate.py"

            # 0. 非 opencode 製品は拒否
            wrong_prod = run_cmd(
                sys.executable, "-B", delegate_py, "explore", "--product", "codex", "--prompt", "hi",
                env=env, check=False,
            )
            self.assertEqual(wrong_prod.returncode, 2)

            # 1. explore 正常系と読み取り専用違反の失敗系
            exp_ok = run_cmd(
                sys.executable, "-B", delegate_py, "explore", "--product", "opencode",
                "--cd", project, "--prompt", "mul の場所を調べて",
                env=env,
            )
            self.assertIn("calc.py:1", exp_ok.stdout)
            exp_ok_dir = Path(
                next(line for line in exp_ok.stdout.splitlines() if line.startswith("実行フォルダ: "))
                .split(": ", 1)[1]
                .strip()
            )
            exp_ok_status = json.loads((exp_ok_dir / "status.json").read_text(encoding="utf-8"))
            self.assertEqual((exp_ok_status["status"], exp_ok_status["provider"], exp_ok_status["model"], exp_ok_status["effort"]), ("completed", "codex", "gpt-6-luna", "max"))
            self.assertTrue((exp_ok_dir / "answer.md").is_file())
            self.assertTrue((exp_ok_dir / "stdout.jsonl").is_file())
            self.assertFalse((exp_ok_dir / "answer.tmp.md").exists())
            exp_violation = run_cmd(
                sys.executable, "-B", delegate_py, "explore", "--product", "opencode",
                "--cd", project, "--prompt", "TRIGGER_VIOLATION",
                env=env, check=False,
            )
            self.assertEqual(exp_violation.returncode, 1)
            self.assertIn("読み取り専用以外のツール操作が記録されました", exp_violation.stderr)
            exp_bad_dir = Path(
                next(line for line in exp_violation.stderr.splitlines() if line.startswith("実行フォルダ: "))
                .split(": ", 1)[1]
                .strip()
            )
            self.assertEqual(json.loads((exp_bad_dir / "status.json").read_text(encoding="utf-8"))["status"], "failed")
            self.assertFalse((exp_bad_dir / "answer.md").exists())
            self.assertFalse((exp_bad_dir / "answer.tmp.md").exists())
            self.assertTrue((exp_bad_dir / "raw-answer.1.md").is_file())

            # 2. implement -> worktree-run 継続 -> diff -> apply（親リポジトリ無傷確認）
            impl1 = run_cmd(
                sys.executable, "-B", delegate_py, "implement", "--product", "opencode",
                "--cd", project, "--prompt", "DO_IMPLEMENT",
                env=env,
            )
            run_line = next(line for line in impl1.stdout.splitlines() if line.startswith("実行フォルダ: "))
            wt_run_dir = Path(run_line.split(": ", 1)[1].strip())
            self.assertTrue((wt_run_dir / "worktree").is_dir())
            # 適用前は親リポジトリがまだ変更されていないこと
            self.assertIn("a + b", (project / "calc.py").read_text(encoding="utf-8"))

            # 同一 worktree への差し戻し継続と旧ログ連番退避
            impl2 = run_cmd(
                sys.executable, "-B", delegate_py, "implement", "--product", "opencode",
                "--worktree-run", wt_run_dir, "--prompt", "DO_FOLLOWUP_IMPL",
                env=env,
            )
            self.assertEqual(impl2.returncode, 0)
            self.assertTrue((wt_run_dir / "delegate-answer.1.md").is_file())

            # Codex 側（AGENT_SKILLS_PRODUCT=codex）から OpenCode の worktree を破棄・反映しようとすると拒否される
            cross_wt = run_cmd(
                sys.executable, "-B", scripts_dir / "worktree.py",
                "cleanup", wt_run_dir, "--discard",
                env={**env, "AGENT_SKILLS_PRODUCT": "codex"},
                check=False,
            )
            self.assertEqual(cross_wt.returncode, 2)
            self.assertIn("対象製品", cross_wt.stderr)

            # 隔離 worktree 上での check は worktree.lock を取って正常実行できる
            wt_chk = run_cmd(
                sys.executable, "-B", delegate_py, "check", "--product", "opencode",
                "--cd", wt_run_dir / "worktree", "--prompt", "worktree 内検査",
                env=env,
            )
            self.assertEqual(wt_chk.returncode, 0)

            diff_res = run_cmd(
                sys.executable, "-B", delegate_py, "diff", "--product", "opencode", wt_run_dir,
                env=env,
            )
            patch_path = Path(diff_res.stdout.strip())
            self.assertTrue(patch_path.is_file())
            self.assertIn("int(a) * int(b)", patch_path.read_text(encoding="utf-8"))

            # applying マーカー残存中は --worktree-run 継続を拒否する
            (wt_run_dir / "applying").write_text("in_progress\n", encoding="utf-8")
            applying_fail = run_cmd(
                sys.executable, "-B", delegate_py, "implement", "--product", "opencode",
                "--worktree-run", wt_run_dir, "--prompt", "DO_FOLLOWUP_IMPL",
                env=env, check=False,
            )
            self.assertEqual(applying_fail.returncode, 2)
            self.assertIn("applying", applying_fail.stderr)
            (wt_run_dir / "applying").unlink()

            # apply --keep で反映済み（applied.patch 存在）にした後は --worktree-run 継続を拒否する
            run_cmd(
                sys.executable, "-B", delegate_py, "apply", "--product", "opencode", "--keep", wt_run_dir,
                env=env,
            )
            self.assertIn("int(a) * int(b)", (project / "calc.py").read_text(encoding="utf-8"))
            self.assertTrue((wt_run_dir / "applied.patch").is_file())
            applied_fail = run_cmd(
                sys.executable, "-B", delegate_py, "implement", "--product", "opencode",
                "--worktree-run", wt_run_dir, "--prompt", "DO_FOLLOWUP_IMPL",
                env=env, check=False,
            )
            self.assertEqual(applied_fail.returncode, 2)
            self.assertIn("applied.patch", applied_fail.stderr)

            run_cmd(
                sys.executable, "-B", delegate_py, "cleanup", "--product", "opencode", wt_run_dir,
                env=env,
            )
            self.assertFalse((wt_run_dir / "worktree").exists())

            # 3. check: メイン作業ツリー dirty 時は --read-only / --allow-dirty なしで保護停止
            dirty_fail = run_cmd(
                sys.executable, "-B", delegate_py, "check", "--product", "opencode",
                "--cd", project, "--prompt", "テストを実行",
                env=env, check=False,
            )
            self.assertEqual(dirty_fail.returncode, 2)
            self.assertIn("未コミット変更", dirty_fail.stderr)

            # --read-only なら dirty でも安全に実行可能
            ro_ok = run_cmd(
                sys.executable, "-B", delegate_py, "check", "--product", "opencode",
                "--cd", project, "--read-only", "--prompt", "ログを調査",
                env=env,
            )
            self.assertIn("sandbox=read-only", ro_ok.stdout)

            # clean にしてから実行中に予期せぬファイル変更が起きた場合は failed_unexpected_edits で検知
            run_cmd("git", "checkout", "--", "calc.py", cwd=project, env=git_env)
            unexpected = run_cmd(
                sys.executable, "-B", delegate_py, "check", "--product", "opencode",
                "--cd", project, "--prompt", "DO_UNEXPECTED_EDIT",
                env=env, check=False,
            )
            self.assertEqual(unexpected.returncode, 1)
            self.assertIn("変更が検出されました", unexpected.stderr)

    def test_link_unlink_and_check_skills_opencode_compat_warnings(self) -> None:
        with tempfile.TemporaryDirectory(prefix="oc-link-check-") as td:
            base = Path(td)
            home = base / "home"
            bin_dir = base / "local-bin"
            fake_bin = base / "fake-bin"
            home.mkdir()
            bin_dir.mkdir()
            fake_bin.mkdir()

            # Claude Code 側のスキルが 1 件存在する状況を作る
            claude_skill = home / ".claude/skills/polish-instructions"
            claude_skill.mkdir(parents=True)
            (claude_skill / "SKILL.md").write_text("---\nname: polish-instructions\ndescription: x\n---\n", encoding="utf-8")

            write_executable(fake_bin / "opencode", '#!/bin/sh\necho "opencode v2.5.1"\n')
            # 親環境のログイン済み codex/claude/agy に左右されないよう PATH をシステム基本コマンド＋fake_bin に限定
            env = clean_git_env(home)
            env["AGENT_SKILLS_BIN_DIR"] = str(bin_dir)
            env["PATH"] = f"{bin_dir}{os.pathsep}{fake_bin}{os.pathsep}/usr/bin{os.pathsep}/bin"

            # 1. 未リンク状態での check_skills --product opencode: ~/.claude/skills 露出警告と単体既定 root レビュー表示を確認
            chk_before = run_cmd(
                sys.executable, "-B", REPO_ROOT / "scripts/check_skills.py",
                "--product", "opencode",
                env=env,
            )
            self.assertIn("OpenCode スキルの基本確認", chk_before.stdout)
            self.assertIn("互換ディレクトリ（`~/.claude/skills/`）の露出確認", chk_before.stdout)
            self.assertIn("polish-instructions", chk_before.stdout)
            self.assertIn("実装差分: root", chk_before.stdout)
            self.assertIn("単体既定", chk_before.stdout)

            # 2. 外部 CLI 未ログインでの link-skills.sh --opencode: 単体既定 root のまま設定ファイルは未作成、全 21 スキルがシャドーイングされる
            link_res = run_cmd("bash", REPO_ROOT / "scripts/link-skills.sh", "--opencode", env=env)
            self.assertIn("[opencode]", link_res.stdout)
            self.assertTrue((home / ".config/opencode/skills/polish-instructions").is_symlink())
            self.assertTrue((home / ".config/opencode/agents/followup-reviewer.md").is_symlink())
            oc_cfg = home / ".config/agent-skills/reviews/opencode.json"
            self.assertFalse(oc_cfg.exists())

            cli = bin_dir / "agent-skills"
            chk_after = run_cmd(cli, "check-skills", "--product", "opencode", env=env)
            self.assertNotIn("互換ディレクトリ（`~/.claude/skills/`）の露出確認", chk_after.stdout)
            self.assertIn("利用可能", chk_after.stdout)
            self.assertIn("実装差分: root", chk_after.stdout)
            self.assertIn("探索・実装・検査委任（Codex CLI）", chk_after.stdout)
            self.assertNotIn("調査委任（Claude CLI）", chk_after.stdout)

            # 2b. 外部 CLI（codex + claude）ログイン後に再リンクすると外部担当のみ（astra, opus）が自動設定される
            write_executable(
                fake_bin / "codex",
                '#!/bin/sh\nif [ "$1" = "login" ] && [ "$2" = "status" ]; then echo "Logged in using ChatGPT"; exit 0; fi\nexit 1\n',
            )
            write_executable(
                fake_bin / "claude",
                '#!/bin/sh\nif [ "$1" = "auth" ] && [ "$2" = "status" ]; then echo \'{"loggedIn":true}\'; exit 0; fi\nexit 1\n',
            )
            run_cmd("bash", REPO_ROOT / "scripts/link-skills.sh", "--opencode", env=env)
            self.assertTrue(oc_cfg.is_file())
            self.assertEqual(json.loads(oc_cfg.read_text(encoding="utf-8")), {"version": 1, "changes": ["astra", "opus"]})

            # 3. --unlink --opencode 時に ~/.claude/skills 残存注記が出る
            unlink_res = run_cmd("bash", REPO_ROOT / "scripts/link-skills.sh", "--unlink", "--opencode", env=env)
            self.assertIn("unlinked", unlink_res.stdout)
            self.assertIn("互換", unlink_res.stderr)


if __name__ == "__main__":
    unittest.main()
