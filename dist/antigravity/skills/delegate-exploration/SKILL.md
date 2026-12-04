---
name: delegate-exploration
description: "定義・利用箇所・既存パターンを広く調べるとき、Root と同じ推論レベルの Hydrogen に読み取り専用で探索を任せる。"
---

# コードの広い探索を任せる

定義、利用箇所、既存実装、影響範囲について、読み取り専用で根拠を集める。調査結果の解釈や設計・削除の判断はメインが担う。

1. 対象、質問、検索範囲と手がかりを決める。秘密情報は渡さない。
2. 読み取り専用の探索をサブエージェントに任せる。独立した質問は分けて並行に進められる。
3. 結論、根拠の `path:line`、検索範囲、残る不確実性を受け取る。

## Antigravityでの実行方法

定義、呼び出し元、既存パターン、影響範囲が広く散らばる読み取り専用の探索を Gemini 4 Hydrogen に任せる。場所が分かっている短い確認や、設計・削除判断の根拠に直結するコードはRootが直接読む。

CLIでは現在の会話で `/model` と `/effort` を確認し、選択中の Root モデルとその推論レベルを確かめる。画面の `Extra` は `xhigh` として指定する。空欄、`auto`、取得不能、またはHydrogenが提供しないeffortの場合は委任しない。標準OrchestratorでPlanner が選択中の Root、Executor が Hydrogen で、両方が同じeffortと確認できている場合は、そのhandoffで探索を依頼しrunnerを二重起動しない。

標準 Orchestrator を使わない Rootでは、調査対象、質問、検索範囲を書いた `prompt.md` を実行フォルダに用意し、runnerへRootのmodelとeffortを明示する。runnerはPATH上の `agy`、または公式インストール先 `~/.local/bin/agy` を探す。`agy models` のHydrogen ID、stream-jsonの `init.model`、`result.status` と応答本文を確認し、全条件が合う場合だけ成功として扱う。モデル、effort、ログイン状態を確認できない場合は委任未完了として記録する。Rootが代わりに調べる場合はRootによる代行と明記する。

```bash
python3 -I -S -B <このスキル>/scripts/run_hydrogen.py run --root-model <選択中のRootモデル> --root-effort <Rootのeffort> --mode plan --deny-workspace-writes --cd <対象リポジトリ> --prompt-file <実行フォルダ>/prompt.md
```

`--mode plan` と `--deny-workspace-writes` を使い、作業ディレクトリのファイルを編集しない。調査結果は結論、根拠の `path:line`、検索範囲、残る不確実性を含める。削除の根拠に「見つからなかった」を使う場合は、Rootも別途検索して確かめる。
