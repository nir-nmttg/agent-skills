---
name: delegate-implementation
description: "編集範囲と確認方法が決まったら、短い修正も含めて Root と同じ推論レベルの Hydrogen に実装を任せる。"
---

# 実装を委任する

要件、担当範囲、完了条件、確認方法が決まったコードや文書の編集に使う。設計の選択や原因調査、認証・認可・課金・公開範囲に関する重要な判断、小さく簡単に確認できる修正は、製品別の実行章で別の方針が定められていなければメインが担当する。委任先や隔離した作業場所を用意できないとき、または委任を省くよう求められたときもメインが実装する。

1. 変更対象と契約が重ならず、互いの結果を待たずに確かめられる仕事だけを並行にする。依存する変更は先行分を取り込んでから始める。
2. 各作業に要件、完了条件、担当ファイル、参考箇所、確認方法を渡す。秘密情報は含めない。
3. 終了後に差分と、制約で止められた操作の影響を調べ、要件・担当範囲・既存の挙動に合う変更だけを統合する。
4. 統合後、担当範囲と完了条件に沿って変更を確認し、実行できなかった項目は未確認として記録する。

## Antigravityでの実行方法

選択中の Rootが要件・担当範囲・確認方法を決め、差分を統合して最終確認する。実装と指定されたテストは Gemini 4 Hydrogen に任せる。Antigravityでは短い編集や短いテストも同じ割り当てにする。

CLIでは現在の会話で `/model` と `/effort` を確認し、現在の Root モデルとその推論レベルを確かめる。画面の `Extra` はCLIの `xhigh` として指定する。Rootのmodelやeffortが空、`auto`、取得不能、またはHydrogenが提供しない値なら推測せず、委任を開始しない。

現在の会話が標準Orchestratorで、Planner が選択中の Root、Executor が Hydrogen で、両者の推論レベルが同じと確認でき、対象作業場所も正しい場合は、その標準handoffに実装とテストを任せる。この場合はrunnerや別の `agy` を起動しない。CLIでは `/model` のOrchestrator行からv1.5.14以降TabでExecutorとeffortを確認できる。アプリでは Model selector と Settings > Models > Orchestrator Settings を確認する。

標準 Orchestrator を使わない Rootでは `run_hydrogen.py` が分離したHydrogen CLIを起動する。runnerは `agy models` で対象effortのモデルが使えることを確認し、`--sandbox --output-format stream-json` で起動する。`init.model` が `gemini-4-hydrogen-<Rootのeffort>` と一致し、`result.status` が `SUCCESS` で応答が空でない場合だけ成功として扱う。確認できない場合や失敗した場合はHydrogen委任の未完了として記録する。Rootが代わりに作業を続ける場合もHydrogenが完了したものと扱わず、Rootによる代行と明記する。

1. タスクごとに実行フォルダと独立worktreeを作る。

   ```bash
   python3 -I -S -B <このスキル>/scripts/worktree.py prepare [--cd <リポジトリ>]
   ```

   出力された実行フォルダに要件、完了条件、担当ファイル、参考箇所、確認方法を書いた `prompt.md` を置く。秘密情報は含めない。文書は残す事実やリンクで確かめる。テスト整理では検出する不具合と観測点を保つ。

2. 標準Orchestratorを使わない場合は、作業ディレクトリをworktreeにして同じRoot effortをrunnerへ渡す。runnerがPATH上で `agy` を見つけられないときは公式インストール先 `~/.local/bin/agy` を調べる。

   ```bash
   python3 -I -S -B <このスキル>/scripts/run_hydrogen.py run --root-model <選択中のRootモデル> --root-effort <Rootのeffort> --cd <実行フォルダ>/worktree --prompt-file <実行フォルダ>/prompt.md
   ```

3. 完了後、worktreeの差分を保存して、Rootが要件・担当範囲・既存の挙動と照合する。

   ```bash
   python3 -I -S -B <このスキル>/scripts/worktree.py diff <実行フォルダ>
   ```

   合意した差分だけを反映し、統合後に必要な確認と `implementation-review` を行う。

   ```bash
   python3 -I -S -B <このスキル>/scripts/worktree.py apply <実行フォルダ>
   python3 -I -S -B <このスキル>/scripts/worktree.py cleanup <実行フォルダ>
   ```

   CLIが停止したり途中で中断した場合は、同じ実行フォルダとworktreeを残す。再開前に差分を調べ、同じ `prompt.md` とRoot effortでHydrogenに続けさせる。反映に失敗した場合もworktreeを残し、`references/recovery.md` の手順を使う。
