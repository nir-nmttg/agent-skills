---
name: delegate-verification
description: "テスト・lint・ビルド・CI の長い出力や失敗の切り分けを Haiku 5.5 に任せ、成否・場所・原因の見立てを受け取る。確認の実行や結果の調査で使う。"
argument-hint: "[--cd <リポジトリ>] [実行するコマンドや範囲]"
allowed-tools: "Bash(python3 -I -S -B *delegate-verification/scripts/changes.py*), Read, Grep, Glob"
---

# 確認を委任する

確認コマンドと条件は依頼内容、変更の影響範囲、プロジェクトの規約から選ぶ。依存を追加・更新した場合は関連テストと脆弱性検査を含める。同じコード・設定・依存・共有サービス・実行条件で得た結果だけを再利用し、入力や条件が変わるか再実行を求められた場合は取り直す。実行結果と原因の見立てを受け取り、成否と未確認範囲を判断するのはメインが担う。

委任先は確認対象のソースや設定を変えず、自動修正・依存更新・マイグレーション・共有サービスの変更を伴わない確認に限定する。種類ごとの条件は [確認の種類ごとの扱い](references/checks.md) に従う。

1. 実行前の状態を記録し、コマンドと条件、ログ保存先を渡す。秘密情報は渡さない。
2. 確認中は対象の入力を保ち、終了後に状態を比較する。変更があれば、利用者の変更を残したまま意図しない差分の有無を調べる。
3. 必要なログを読み、成否、失敗時の対応、実行できなかった確認を報告する。同じ委任先で失敗項目だけを再実行する場合は、実行前の状態を取り直してから再度比較する。

## Claude Code での実行

短い出力で成否が分かる確認や結果自体を読む確認は Claude が行い、テスト全体・複数検査・長い CI ログの切り分けを Haiku に任せる。ユーザーが Claude に直接実行を指定した確認は Claude が行う。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/changes.py" prepare --product claude-code [--cd <dir>]
```

Agent の `subagent_type` に `haiku-checker` を指定し、`model` と `effort` は渡さない。作業場所の絶対パスとログ保存先（`prepare` が返した実行フォルダ）を渡す。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/changes.py" check <実行フォルダ>
```

失敗した確認だけを同じ委任先に再実行する場合は、先に `snap` で現在の状態を取り直してから再度 `check` する。

```bash
python3 -I -S -B "${CLAUDE_SKILL_DIR}/scripts/changes.py" snap <実行フォルダ>
```
