# Fable の利用枠を確認する

Fable を起動する前に `mcp__ccd_session_mgmt__get_usage` を呼ぶ。未読み込みなら ToolSearch の `select:mcp__ccd_session_mgmt__get_usage` で読み込む。

- `plan.status` が `ok` で、`plan.windows` の Fable を含む枠の `percentUsed` が一つでも 99 以上なら、Opus に切り替えて伝える。「Fable だけ」の場合も同じ。Opus が失敗して Fable を代わりに使う場合は、枠が足りなければ代替を省く。
- ツールが使えない、呼び出しが失敗・拒否された、`plan.status` が `ok` でない、Fable の枠が表示されない場合は、Fable のままレビューを進める。
