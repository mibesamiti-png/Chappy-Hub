# Hub / Trading Lab: 最大サイクル数を選ぶ隔離試験

これはソース上の人工試験だけです。通常の画面、既存の公式HLT、実AI、費用、取引データ、正式アップデートには接続しません。
既知の一致する実験用Trading Labチェックアウトと、毎回新しい使い捨てフォルダを選んでください。

1. 開始前に 1〜5 の整数を選び、同じ値 `--approve-max-cycles` で明示します。選択を省く場合は既定の2です。
2. Labが返した範囲・セッション・上限とHub側の選択が一致してから始まります。両方の使用済み数を各ステップで突合します。
3. 保存した続きには `--resume` だけを使用します。上限は再指定・変更できません。途中の書込み結果が不明なら自動再試行せずに停止します。

例（パスは使い捨ての環境に合わせて指定）:

```text
python dev_hlt_cycle_limit_candidate.py --lab <trusted-lab-candidate> --work-dir <new-sandbox> --max-cycles 5 --approve-max-cycles 5 --pause-after-cycle 2
python dev_hlt_cycle_limit_candidate.py --lab <trusted-lab-candidate> --work-dir <same-sandbox> --status
python dev_hlt_cycle_limit_candidate.py --lab <trusted-lab-candidate> --work-dir <same-sandbox> --resume
```

各コマンドはJSONを標準出力に返します。保存する場合は出力先にリダイレクトしてください。状態を読むだけなら `--status` を使います。
`hub-offline-cycle-agreement.json` はHubの凍結上限・進捗・途中状態、`lab/` はLabが検証した人工成果を保存します。
JSONの `saved_evidence` は固定計算、各サイクルの分析、終了記録のSHA-256を示します。未完了の人工結果は実際の市場評価や独立レビューではありません。
一致するLab実験コミット: `2079a2d9fd1781144f09bb04f0abc35fcd647987`。

これは未配信のCLIです。既存の製品アップデートには含まれません。
