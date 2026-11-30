# JI-01 — Hub / Trading Lab 共同実験計画 Rev.2
2026-11-30 JST / OFFLINE_PASS / J5 BLOCKED_NO_LIVE_AUTHORITY / 実機未許可。
主担当 Hub、Labは保存・復旧・権限・診断担当。共同窓口 [Issue #10](https://github.com/mibesamiti-png/Chappy-Hub/issues/10#issuecomment-7277332052)。本ファイルを唯一の計画正本とし、更新はrevisionと理由を記録。各チャットは起動時にIssueを直接確認。通常のユーザー転記・仲介0。GitHub投稿は相手AIの自動起動を保証しない。

## 固定基準・目的
Hubの判断・数値照合・記憶とLabの人工計算・永続保存が同一終端を扱い、再開で重複計算しないこと。科学性・市場収益・実AI精度改善の主張外。
- Hub Rev35 signed payload 16118aec38e9d61330443b411c04a4ce417f1b38 / manifest 76389b26a0c381ac09089710a17b3ca93e4c8d02、試験基準 902cb338fe42ba29fa09ce4c431e51dc9abb3d5d。PR33 HLT46402815601 / update46402826677 PASS、v0.8.59 cross、Windows DPAPI Rev34→35 PASS、最終文書CI46403692170 PASS。旧更新ch不使用。
- Lab v0.8.61 signed 0ca14075bb3c1c818d6d17c1b8190429a72624df、PR92 CI46409286872 両OS PASS。管理HEAD 9f5349c2e2337413264938cee3688975140c2e54（Lab依頼記載）。配信HEAD・署名確認済み。新リリースのみを理由に再試験しない。
- HLT04 Rev29限定実AI人工2サイクル既存合格（8要求/18tick/1計算/11055 tokens、owner-export証拠）。Rev35実AI効果とは別。
- Lab既存試験: tests/test_runner_zip_hlt_desktop.py の opted_in_signed_cycle、terminal_restart_recovers_only_committed_receipt、active/partial/stop; tests/test_runner_migration_preflight.py の terminal_bridge、single writer、reopen、cutover locked。既存CI証拠を再利用。

## 有限行程
| ID | 担当 | 合格条件 | 状態 |
|---|---|---|---|
| J0 | Hub | 双方SHA・署名・既存CI照合、計画発行 | PASS |
| J1 | Hub | 既存dev_hlt_cross_test.pyの最新pinをv0.8.61へ更新、5ケース両OS。正常2/2 cycle、18/40 tick、8/10模擬判断、1計算、7数値、正常停止。異常回答5要求で拒否、未送信、取消・STOPPED、成功知識混入なし | PASS |
| J2 | Hub/Lab | J1正常ケースにLab既存import_pair/host保存bindingだけ追加。署名付き終端DB1行とHub受領の完全一致、baseline不変、別プロセスread-only reopen、同じ許可下でhost再生成復元時にDB bytes・journal・計算・要求不変、許可喪失時拒否。DesktopLink再起動はLab既存CI参照 | PASS |
| J3 | Lab | 固定v0.8.61単体既存証拠を提示: storage opt-in、終端保存、未commit/期限切れ拒否、破損DB/旧経路停止、locked cutover。具体的不一致のみ修正。Hubクロス再実行なし | PASS |
| J4 | Hub | J1/J2/J3突合、合否固定、必要差分のみ修正。署名・tree一致で試験資産統合。本体変更不要ならRev35維持 | PASS |
| J5 | Hub/Lab | 別実機ゲート: 最新版適用、アカウント/モデル、Lab所有storeの合成保存同意、旧実行停止/非競合、双方の新規有限同意を確認。既存HLT経路1試行、2 cycle・40 tick・10 AI要求・30000 token・30分・計算1回。終端・Lab保存/再起動後照合・Hub知識7項目、停止・使用量をローカル記録。通常仲介0 | BLOCKED_NO_LIVE_AUTHORITY |
| J6 | Hub | J5の独立証拠評価・成功/限定成功/失敗/BLOCKEDを区別した共同報告 | OPEN |

## 上限・終了条件
J1/J2は既存Windows/Linux HLT CI 1候補（従来回帰維持）、最新pinだけ保存検証追加。8分/OS既存上限。失敗時は具体的原因を1件ずつ切り分け修正1回を原則、解消しなければBLOCKED。インフラ一過性は失敗ジョブ再試行1回まで。追加一般機能、別データ、追加仮説なし。実機J5は別途明示許可なしに起動しない。実AI通信0（オフライン）、実市場/2026、旧PR47 COMMAND/PLAN、科学権限/lease/actual cutover、schedule、私有データ/資格情報公開は禁止。人工一時DBのみ、Lab単一writer、Hubは研究DBを直接更新しない（CI read-only照合）。
オフライン成功=J0–J4全合格/証拠固定。署名/結果不一致、失敗/不明、期限/予算/許可喪失、重複・予期せぬ書込は停止。オフライン完了後はJ5条件待ちで停止、繰返さない。実機成功はJ5/J6別記。モデル自由文・科学性・将来収益未検証。ユーザー操作は新規承認等の必須例外のみ、反復転記なし。

## 証拠・連携
Hub: 計画固定SHA、既存CI run/jobログ（JI01_CROSS_TERMINAL）、PR・結果・最終報告。最新pinは模擬GPT transport、実Lab HTTP/kernel/SQLite。別プロセスDB再読込と同一プロセスhost再生成を区別。
Lab: Issue10にJ3状態/固定SHA/CI/case names/制約を1回投稿。既存結果引用可。具体的不具合のみ再現条件/担当/最小修正、私有DB・生ログ公開なし。
Hubが同Issueの最新revision/証拠を読みJ4以降の担当・停止判定を投稿。ユーザーにプロンプト転記を求めない。

## Rev.2 結果固定 — 2026-11-30 JST
Rev.1 candidate 0f64e96db0a3fae8e29eac9e434ad755dc2542cd。PR34 signed merge 6333b013f73fe3ae3cfa8a96fa7239a48bca6b8d、candidate/merge tree c765096f6bfe99697c143e471d906df038cd9f13 一致確認済み。HLT CI46412228363 Windows job141825796748 / Ubuntu job141825796819 と update CI46412241978 PASS。両OSの JI01_CROSS_TERMINAL 実ログで cycles2, ticks18, mock_decisions8, computations1, typed_facts7, lab_terminal_rows1, fresh_process_readback MATCH, same_grant_recovery IDEMPOTENT, inactive_authority_recovery REFUSED, baseline UNCHANGED, real_ai0。同一terminal digest 49eb0f80c57036ffd3616b7bf2c57e075bf77613d55cb189b10545da29af5deb。既存クロス回帰・Windows DPAPIもPASS。
J3: Lab報告 Issue10 comment7277644339、Lab v0.8.61 signed 0ca14075bb3c1c818d6d17c1b8190429a72624df / tested candidate 0740d5d00caad5a5c38488bbf79d5b07e6748a85 tree 9fbd8532975b9a32fffecfc91422d19d139c2d99 一致。HubがCI46409286872両job141815641441/141815640936の5対象caseの明示okを独立照合（報告に記載されたstorage opt-in、terminal bridge、restart recovery、packaged readiness、locked cutover）。重複試験なし。J0–J4 PASS。Rev35維持、本体修正・新版なし。
停止判定: オフライン終了条件達成。J5は実機アクセス・現行版適用・新規有限同意・合成用保存許可・非競合の観測が揃うまでBLOCKED。J6未実施。旧grantの復活・実AI・実市場/2026・PR47・lease/cutover/scheduleなし。DB read-only child processは実行したが、Lab実アプリのOS強制終了やユーザーPC上の復元ではない。Labの実資産import/外部writer退役/科学権限は別ゲート。通常ユーザー転記0。新しい具体的証拠/不具合かJ5の必要条件が成立するまで繰返さない。