---
name: delegate-exploration
description: "定義・利用箇所・既存パターンを広く調べるとき、Root と同じ推論レベルの Hydrogen に読み取り専用で探索を任せる。"
---

# コードの広い探索を任せる

定義、利用箇所、既存実装、影響範囲について、読み取り専用で根拠を集める。場所が分かっている短い確認や、設計・削除判断の根拠に直結するコードはメインが直接読む。調査結果の解釈や設計・削除の判断はメインが担う。

1. 対象、質問、検索範囲と手がかりを決める。秘密情報は渡さない。
2. 読み取り専用の探索を委任先に任せる。独立した質問は分けて並行に進められる。
3. 結論、根拠の `path:line`、検索範囲、残る不確実性を受け取る。削除の根拠に「見つからなかった」を使う場合は、メインでも別途検索して確かめる。

## Antigravity での実行

広い読み取り専用の探索を Root と同じ推論レベルの Gemini 4 Hydrogen に任せる。Root のモデル・推論レベルを確認できない場合は委任を開始しない。標準 Orchestrator の handoff 判定や `run_hydrogen.py` の成否判定（`denied_actions` や権限拒否・空応答時は未完了扱い）は [Hydrogen への委任条件](references/hydrogen.md) に従う。

標準 Orchestrator を使わない Root では、調査対象・質問・検索範囲を書いた `prompt.md` を用意し、このスキルのディレクトリを基準に `--role explore` を付けて実行する（組み込みの読み取り・検索ツールのみ許可し、`write_file(*)`・`command(*)`・外部通信/MCP を遮断する）。

```bash
python3 -I -S -B scripts/run_hydrogen.py run --role explore --root-model <選択中のRootモデル> --root-effort <Rootのeffort> --cd <対象リポジトリ> --prompt-file <実行フォルダ>/prompt.md
```

以下はネットワーク・認証・ホーム配下の設定・Git 一時領域へのアクセスが必要なため、サンドボックス外（ホスト）で実行する: `scripts/run_hydrogen.py`
