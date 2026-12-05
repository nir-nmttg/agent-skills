---
name: delegate-implementation
description: "要件・変更範囲・確認方法が決まった実装や文書編集を、Root と同じ推論レベルの Hydrogen に任せる。独立した変更は worktree ごとに並行して進める。"
---

# 実装を委任する

要件、担当範囲、完了条件、確認方法が決まったコードや文書の編集に使う。設計の選択や原因調査、認証・認可・課金・公開範囲に関する重要な判断、小さく簡単に確認できる修正は、製品別の実行章で別の方針が定められていなければメインが担当する。委任先や隔離した作業場所を用意できないとき、または委任を省くよう求められたときもメインが実装する。

1. 変更対象と契約が重ならず、互いの結果を待たずに確かめられる仕事だけを並行にする。依存する変更は先行分を取り込んでから始める。
2. 各作業に要件、完了条件、担当ファイル、参考箇所、確認方法を渡す。秘密情報は含めない。文書は残す事実やリンクで確かめ、テストの整理では検出する不具合と観測点を保つ。
3. 終了後に差分と、制約で止められた操作の影響を調べ、要件・担当範囲・既存の挙動に合う変更だけを統合する。中断・差し戻し・競合時は [委任が止まったとき・差分を反映できないとき](references/recovery.md) に従う。
4. 統合後、担当範囲と完了条件に沿って変更を確認し、実行できなかった項目は未確認として記録する。必要な設計適合・画面確認の後、ユーザーが省くよう頼んだ場合を除き統合差分を `review-changes` で確認する。予定したレビュアー全員の結果が揃わなければ未レビューと明記し、完了を保留する。

## Antigravity での実行

委任対象の実装と指定されたテストは Root と同じ推論レベルの Gemini 4 Hydrogen に任せる（小さく簡単に確認できる修正は共通方針どおり Root が直接行う）。Root のモデル・推論レベルを確認できない場合は委任を開始しない。標準 Orchestrator の handoff 判定と `run_hydrogen.py` の成否判定（`denied_actions` や権限拒否・空応答時は未完了扱い）は [Hydrogen への委任条件](references/hydrogen.md) に従う。スクリプトはこのスキルのディレクトリを基準に実行する。

1. 独立した worktree と指示書雛形を準備する。

   ```bash
   python3 -I -S -B scripts/worktree.py prepare --product antigravity [--cd <dir>]
   ```

   出力された実行フォルダの `prompt.md` に要件、完了条件、担当ファイル、参考箇所、確認方法を書く。参照パスは worktree 内の相対パスを原則とし、ファイルの移動・削除は `git mv`/`git rm` ではなく通常操作（`mv`/`rm` 等）で行うよう伝える。

2. 標準 Orchestrator を使わない場合は、worktree を作業ディレクトリにして同じ Root effort で `--role implement` を付けて Hydrogen を起動する。

   ```bash
   python3 -I -S -B scripts/run_hydrogen.py run --role implement --root-model <選択中のRootモデル> --root-effort <Rootのeffort> --cd <実行フォルダ>/worktree --prompt-file <実行フォルダ>/prompt.md
   ```

3. 完了後に差分を確認して統合し、成功後に片づける。途中失敗や権限拒否で部分編集が残った場合・競合時は [委任が止まったとき・差分を反映できないとき](references/recovery.md) に従って `worktree.py diff` で差分を確認し、再開するか worktree を作り直すかを判断する。

   ```bash
   python3 -I -S -B scripts/worktree.py diff <実行フォルダ>
   python3 -I -S -B scripts/worktree.py apply --cleanup <実行フォルダ>
   ```

以下はネットワーク・認証・ホーム配下の設定・Git 一時領域へのアクセスが必要なため、サンドボックス外（ホスト）で実行する: `scripts/worktree.py`・`scripts/run_hydrogen.py`
