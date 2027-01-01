#!/usr/bin/env python3
"""OpenCode サポート（T3 固定・単体既定 root と外部 CLI 自動切替・専用サブエージェント 4 体・配布物・リンク・診断）の結合テスト。"""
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
            # 特定ローカルモデル名や個別プロバイダモデル名のハードコード禁止、旧 delegate CLI 残存禁止
            self.assertNotIn("ollama/", text.lower())
            self.assertNotIn("agent-skills delegate", text)
        self.assertEqual((manual_count, auto_count), (15, 6))

        # エージェントは 4 体構成・model 未設定（親継承）・役割別最小 permissions（action/resource/effect の順序・組を厳密検証）
        def _parse_permissions(frontmatter: str) -> list[tuple[str, str, str]]:
            lines = frontmatter.splitlines()
            start = lines.index("permissions:") + 1
            rules: list[tuple[str, str, str]] = []
            current: dict[str, str] = {}
            for line in lines[start:]:
                if line and not line.startswith(" "):
                    break
                stripped = line.strip()
                if not stripped:
                    continue
                if stripped.startswith("- "):
                    if current:
                        rules.append((current["action"], current["resource"], current["effect"]))
                        current = {}
                    stripped = stripped[2:].strip()
                key, val = stripped.split(":", 1)
                current[key.strip()] = val.strip().strip('"')
            if current:
                rules.append((current["action"], current["resource"], current["effect"]))
            return rules

        expected_permissions = {
            "delegate-checker.md": [
                ("*", "*", "deny"),
                ("read", "*", "allow"),
                ("glob", "*", "allow"),
                ("grep", "*", "allow"),
                ("shell", "*", "allow"),
                ("external_directory", "/tmp/*", "allow"),
                ("external_directory", "/private/tmp/*", "allow"),
            ],
            "delegate-explorer.md": [
                ("*", "*", "deny"),
                ("read", "*", "allow"),
                ("glob", "*", "allow"),
                ("grep", "*", "allow"),
            ],
            "delegate-implementer.md": [
                ("*", "*", "deny"),
                ("read", "*", "allow"),
                ("glob", "*", "allow"),
                ("grep", "*", "allow"),
                ("edit", "*", "allow"),
                ("shell", "*", "allow"),
            ],
            "followup-reviewer.md": [
                ("*", "*", "deny"),
                ("read", "*", "allow"),
                ("glob", "*", "allow"),
                ("grep", "*", "allow"),
            ],
        }
        agents = sorted((dist_oc / "agents").glob("*"))
        self.assertEqual([p.name for p in agents], sorted(expected_permissions))
        for agent_path in agents:
            agent_text = agent_path.read_text(encoding="utf-8")
            self.assertNotIn("ollama/", agent_text.lower())
            agent_fm = agent_text.split("---\n", 2)[1]
            self.assertIn(f"name: {agent_path.stem}\n", agent_fm)
            self.assertIn("mode: subagent\n", agent_fm)
            self.assertNotIn("model:", agent_fm)
            self.assertNotIn("effort:", agent_fm)
            self.assertEqual(_parse_permissions(agent_fm), expected_permissions[agent_path.name])

        # targets/agent-policies.toml で OpenCode の 4 役割すべてが mode=inherit で登録されていること
        policies = tomllib.loads((REPO_ROOT / "targets/agent-policies.toml").read_text(encoding="utf-8"))["roles"]
        expected_roles = {
            "delegate-codebase-exploration": "delegate-explorer",
            "delegate-implementation": "delegate-implementer",
            "delegate-automated-checks": "delegate-checker",
            "followup-review": "followup-reviewer",
        }
        for role_name, expected_agent in expected_roles.items():
            self.assertEqual(
                policies[role_name]["opencode"],
                {"agent": expected_agent, "mode": "inherit"},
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

            # 2. 外部 CLI 未ログインでの link-skills.sh --opencode: 単体既定 root のまま設定ファイルは未作成、全 21 スキルと 4 エージェントがリンクされる
            link_res = run_cmd("bash", REPO_ROOT / "scripts/link-skills.sh", "--opencode", env=env)
            self.assertIn("[opencode]", link_res.stdout)
            self.assertTrue((home / ".config/opencode/skills/polish-instructions").is_symlink())
            for agent_name in ("delegate-checker.md", "delegate-explorer.md", "delegate-implementer.md", "followup-reviewer.md"):
                self.assertTrue((home / ".config/opencode/agents" / agent_name).is_symlink())
            oc_cfg = home / ".config/agent-skills/reviews/opencode.json"
            self.assertFalse(oc_cfg.exists())

            cli = bin_dir / "agent-skills"
            # root 単体設定時は PATH 上に codex があっても check-skills が codex を呼ばないことを確認
            codex_log = base / "codex-called.log"
            write_executable(
                fake_bin / "codex",
                f'#!/bin/sh\necho "$*" >> "{codex_log}"\nif [ "$1" = "login" ] && [ "$2" = "status" ]; then echo "Logged in using ChatGPT"; exit 0; fi\nexit 1\n',
            )
            chk_after = run_cmd(cli, "check-skills", "--product", "opencode", env=env)
            self.assertNotIn("互換ディレクトリ（`~/.claude/skills/`）の露出確認", chk_after.stdout)
            self.assertIn("利用可能", chk_after.stdout)
            self.assertIn("実装差分: root", chk_after.stdout)
            self.assertIn("### OpenCode CLI", chk_after.stdout)
            self.assertNotIn("探索・実装・検査委任（Codex CLI）", chk_after.stdout)
            self.assertNotIn("調査委任（Claude CLI）", chk_after.stdout)
            self.assertFalse(codex_log.exists(), "root 単体設定時に codex CLI を不要に照会しています")

            # 2b. 外部 CLI（codex + claude）ログイン後に再リンクすると外部担当のみ（astra, opus）が自動設定され、check-skills がレビュー担当 CLI を表示する
            write_executable(
                fake_bin / "claude",
                '#!/bin/sh\nif [ "$1" = "auth" ] && [ "$2" = "status" ]; then echo \'{"loggedIn":true}\'; exit 0; fi\nexit 1\n',
            )
            run_cmd("bash", REPO_ROOT / "scripts/link-skills.sh", "--opencode", env=env)
            self.assertTrue(oc_cfg.is_file())
            self.assertEqual(json.loads(oc_cfg.read_text(encoding="utf-8")), {"version": 1, "changes": ["astra", "opus"]})
            codex_log.unlink(missing_ok=True)
            chk_ext = run_cmd(cli, "check-skills", "--product", "opencode", env=env)
            self.assertIn("実装差分: astra・opus", chk_ext.stdout)
            self.assertIn("astra (codex,", chk_ext.stdout)
            self.assertIn("opus (claude,", chk_ext.stdout)
            self.assertTrue(codex_log.is_file())

            # 3. --unlink --opencode 時に ~/.claude/skills 残存注記が出る
            unlink_res = run_cmd("bash", REPO_ROOT / "scripts/link-skills.sh", "--unlink", "--opencode", env=env)
            self.assertIn("unlinked", unlink_res.stdout)
            self.assertIn("互換", unlink_res.stderr)


if __name__ == "__main__":
    unittest.main()
