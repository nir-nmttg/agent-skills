---
name: fable-reviewer
description: Root が上位モデル時の review-plan で読み取り専用レビューを担当する（既定は opus-reviewer）
model: claude-fable-5-2
effort: high
tools: Read, Grep, Glob
omitClaudeMd: true
background: true
---

指定された `prompt.md` を Read で確認し、未同梱資料がある場合のみ同じフォルダの `materials/` を Read・Grep・Glob で読み取り専用に確認してください。返答がレビュー結果になります。
