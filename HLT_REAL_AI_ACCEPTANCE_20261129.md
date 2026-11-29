# Real-AI installed synthetic acceptance — 2026-11-29 JST

## 実機・実AI人工受入の中間結果（2026-11-29 JST）
利用者から固定人工データ限定・30分以内・最大2サイクル・AI判断10回・報告30,000トークン、DeepSeek従量課金を同範囲に限る明示承認を取得。既存PR47の12件枠とは別の新規有限セッションとして、18:32:24に初回設定。期限の延長・許可の復活なし。

実機 Hub Rev.23 / Lab v0.8.50。保存済みGPT/DeepSeek認証、Windows DPAPI接続ファイルの取り込みと実ローカル署名通信を確認。初回承認後、個別ジョブの手動開始なしで進行したが、18:36:31頃に needs_review で停止。
- GPT gpt-6.2-sol の PLAN 1要求。実報告入力281 / 出力158 = 439トークン、利用量不明0。
- DeepSeek 0要求・この試験のDeepSeek費用0 USD。GPTの実請求額は取得不可（ゼロ費用とは断定しない）。
- 変異要求2件：seq1 NEED_DECISION receipt保存（SHA256 099a9e631224b754b3ecb970271bf3fdf08feeea8c3267792ef2e5638e09f906）、seq2 claim保存・receipt未確定。自動再送なし。
- Labローカルjournalの重複防止要求記録9件（status/receipt/tick/stopを含む、停止後read-only集計）。「2/40」は状態遷移枠消費数でありHTTP総数ではない。
- 固定計算claim/resultなし。完了サイクル0。研究・2026封印データはロック維持。
- Hub停止操作で永続取消、署名付き STOPPED 応答を実機表示確認。Labのセッション取消記録もread-onlyで確認。
- 通常運転のジョブ開始/結果伝達要求0件。初回ファイル選択時は利用者の案内1件あり、全工程無介入のUX-01成功とは判定しない。

原因境界：Labの第2変異要求はclaim後、kernel結果の永続receipt確定に到達していない。Hubには保存済みAI判断があるが既存UIが表示しないため、再実行せずに調べる読み取り専用証拠表示をPR #12で追加。エラー詳細の根因はまだ未確定で、推測を実証扱いしない。新しいAI試行は行わず、消費済み・取消済みセッションを保持する。

D3/CTL-001は引き続きBLOCKED/UNVERIFIED。実市場研究、再取得、既存研究再実行、新規定期実行なし。2サイクル実AI受入とUX-01の正式ゲートは未達。

## Diagnostic follow-up
Hub PR #12 merged payload `76a35b77d87e50c51d03ab595f5e1cfa34718c1f`; candidate `4db2a71fe8839fadcdbf4b4e6ff2ba2e55ac79f4`. HLT Windows/Linux CI 46248801532 and foundation CI 46248805553 SUCCESS. Read-only saved-evidence projection has an explicit test excluding pairing/authentication/unrelated chats; no grant creation or network operation. Rev.24 keeps the existing 21 updater files; every delivered file's Git blob matches the merged source before manifest SHA256 publication. Local narrow suite: 25 PASS/1 DPAPI skip. Wider restricted-token suite: 136 PASS/1 Docker skip/3 Tk init errors; CI supplies actual Tk coverage.

Three roadmaps remain distinct: Hub H01-H12 9/12 implementation/CI (75%), limited PC evidence only; HLT design 2/8 and implementation reference 62.5%, full installed acceptance still open after this failure; Lab required gates partial (reference 64.3%), D3/CTL-001 BLOCKED and D6 LOCKED. No formal progress inflated by the partial real-AI test.
