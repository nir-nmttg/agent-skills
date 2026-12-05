#!/usr/bin/env python3
"""選択済みのレビュー担当が使うコマンドと認証を確認する。"""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from omni_review import PRODUCTS, read_config
from review_providers import EFFORTS, get_agy_availability, resolve_agy, reviewer_model


def login(provider):
    command = shutil.which(provider)
    if not command:
        return "CLI が見つかりません"
    args = ["auth", "status"] if provider == "claude" else ["login", "status"]
    try:
        checked = subprocess.run([command, *args], timeout=20, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return "ログイン状態を確認できません"
    return "ログイン済み" if checked.returncode == 0 else "未ログインまたは確認できません"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("product", choices=PRODUCTS)
    product = parser.parse_args().product
    print("\n**現在のレビュー担当**\n")
    try:
        config = read_config(product)
    except (ValueError, OSError) as error:
        print(f"設定を確認できません: {error}")
        return
    print("設計: " + "・".join(config["plan"]))
    print("実装・設計適合: " + "・".join(config["diff"]))
    names = list(dict.fromkeys(config["plan"] + config["diff"]))
    routes = {
        name: reviewer_model(name, product) for name in names
    }
    providers = {provider for provider, _ in routes.values()}
    checks = {provider: login(provider) for provider in sorted(providers & {"codex", "claude"})}
    if "agy" in providers:
        with TemporaryDirectory(prefix="preflight-models-") as directory:
            available, error = get_agy_availability(resolve_agy(), names, Path(directory), product)
    for name, (provider, model) in routes.items():
        if provider == "agy":
            levels = [level for level in EFFORTS if f"{model}-{level}" in available]
            state = f"モデル一覧に掲載（対応: {'/'.join(levels)}）" if levels else error or "モデル一覧にありません"
        elif provider == "agent":
            state = f"Claude Code の Agent 一覧で {name}-reviewer を確認"
        else:
            state = checks[provider]
        print(f"- {name} ({provider}, {model}): {state}")
    print("実際の応答は omni-review-config で確認できます。")


if __name__ == "__main__":
    main()
