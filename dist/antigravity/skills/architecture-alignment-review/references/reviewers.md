# Antigravity で使うレビュー担当

| 用途 | 未設定時 | 追加できる担当と認証 |
| --- | --- | --- |
| 設計 | Carbon（agy） | Fable（Claude Code CLI）、Astra（Codex CLI） |
| 実装・設計適合 | Neon（agy） | Opus（Claude Code CLI）、Sol（Codex CLI） |

全担当に Root の推論レベルを `--effort` で渡す。対象モデルの上限を超える場合は、そのモデルが対応する最大の推論レベルで実行し、要求値と適用値を記録する。組み合わせの確認・変更は `/omni-review-config` で行う。選んだモデルや認証が使えない場合は、その担当の状態と理由が実行記録に残る。
