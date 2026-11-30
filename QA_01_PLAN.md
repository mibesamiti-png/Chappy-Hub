# QA-01 — Hub / Trading Lab 共同品質監査・改善計画 Rev.4
2026-11-30 JST / AUDIT_IN_PROGRESS。ユーザーの継続指示により監査開始。Hub主担当、Lab独立担当。共同窓口 Issue #10。唯一の計画正本は本書。変更時はrevision・理由・証拠を記録。
## 目的と境界
UIを後工程扱いせず、AI/人間の操作性、状態の正確さ、安全性、証拠取得、資源効率を品質要件に含める。固定開始点 Hub Rev35 9ba41e3289b4af2d1ea65cfb41e0f1167bd99f47（payload 16118aec38e9d61330443b411c04a4ce417f1b38）、Lab v0.8.61 0ca14075bb3c1c818d6d17c1b8190429a72624df、Lab管理9f5349c2e2337413264938cee3688975140c2e54。JI-01 Rev3 J0–4 PASS、J5 FAIL_SAFE_STOP/J6 RECORDED_FAIL、旧許可終了。実機報告 JI_01_INSTALLED_RESULT_20261130.md と Issue10 comment7279624993 を再利用。
監査は現行GUI/設定/状態遷移/保存/通信/更新・復元/資源利用/AI回答契約の限定範囲。全面書換え、別の基盤構築、一般機能追加なし。市場/2026/PR47/lease/cutover/科学権限/私有データ公開/新規実AI/定期実行なし。監査中は本体配信を変更しない。
## 段階と担当
| Gate | 担当 | 合格・終了条件 | 状態 |
|---|---|---|---|
| Q0 | Hub | 固定基準・監査範囲・担当・基準の共有 | PASS |
| Q1H | Hub | 下記H01–H08の静的確認、確認済み欠陥と未再現候補を分離、既存証拠・未測定を記録 | COMPLETE_STATIC |
| Q1L | Lab | 下記L01–L06を固定版で監査、既存試験再利用、具体的再現方法・影響・最小修正案をIssueへ報告 | COMPLETE_STATIC |
| Q2 | Hub | 両報告を突合、P0/P1/P2優先順位と修正範囲を確定、担当重複なし、公開境界を決定 | PASS |
| Q3 | Hub/Lab | 確定した具体的欠陥を担当ごとに最小修正、関連既存テスト＋必要な追加試験、正式配信は正確なCIと署名/tree/manifest確認後 | IN_PROGRESS |
| Q4 | Hub | 横断回帰と品質指標確認、実機未測定を明示、追加開発停止条件判定 | OPEN |
| Q5 | Hub/Lab | 認可済み実機で設定・UI・証拠・復元を確認。実AI再試行は別の計画・新規明示同意のみ | BLOCKED_LIVE_ACCESS |
## Hub監査項目
各項目の状態は CONFIRMED_STATIC（コードで確認された構造）/ REPRODUCED（実際の再現）/ RISK_TO_VERIFY（未再現）/ EXISTING_PASS（限定証拠）/ UNVERIFIED を区別。重大度は影響と再現可能性で確定。
- H01 P0: app/hlt_desktop.py:288–367 settings 700x480、全履歴Labelに連結、スクロールなし、下部操作ボタン。ユーザー実機観察あり。構造CONFIRMED_STATIC。現行履歴0/1/5/上限・狭幅/DPIで実Tk配置を測る。Lab tests/test_runner_layout.py方式再利用。固定操作部、履歴scroll、折返し、現在状態を分離。UI最大化強制なし。
- H02 P0: 同settings:303–364 preflight例外None/一律エラー、モデル・project・pairing・authority前提が分散。CONFIRMED_STATIC。原因別コード→安全な表示と次の行動、読取確認のみ、自動許可なし。設定の所要時間/GUI操作回数は未計測。
- H03 P0: settings非同期preflightと承認callbackの間のclose/update/busy/project/model/identity/期限変更を点検。初回busy検査とidentity/期限再照合あり、callback側の全条件再確認はRISK_TO_VERIFY、権限違反が生じたとは主張しない。既存scheduler/Store/guard再利用、stale/unknownは停止。
- H04 P0: snapshot/poll:115–258 rows[-1]代表表示、履歴とactive状態の優先順点検。CONFIRMED_STATICな選択方式、誤表示の再現は未確認。複数project/取消/期限/不明/接続中を区別。停止済みと待機の混同を防ぐ。
- H05 P1: evidence/evidence_window:134–166 全履歴JSONテキストのみ、ファイル保存UIなし。実Workは手動コピー/別editor保存。CONFIRMED_STATIC + 実機報告。既存暗号化Store/台帳/ローカル証拠を再利用、選択実行単位・自動確定・再起動/重複なし。保存失敗は明示、計算/AI再試行しない。生応答・ID・私有パス・資格情報を外部へ出さない。秘密のない固定集計allowlistのみ、固定宛先・別承認・新規のみ・readbackの既存integrated_ui.py:1230 publish_resultを再利用候補。公開同意未取得ならローカルのみ。GitHubは私有バックアップではない。
- H06 P1: app/hlt_local.py:776–841 CRITIQUE/REASSESSの文字契約、ANALYSIS限定の7型付き数値。JI-01実機309/300違反、誤数値は別の手動確認。制限緩和/切詰め/無断再送なし。批評の数値が検証できる範囲、未検証自由文の区別、短い指示・有限訂正の設計候補を比較。訂正実行は既存承認枠を越えない別仕様/検証が必要。
- H07 P0/P2: 既存Rev35の停止・再起動・DPAPI/更新証拠を再利用。接続準備中のclose/drainと証拠保存の競合、更新・書込権限、UI状態を検査。J5 stopped-run scopeのみPASS、成功terminal実機未到達。未知の権限/結果を成功扱いしない。
- H08 P2: pollは既存idle1秒/active250ms throttling、実CPU改善ユーザー報告あり。代表表示・証拠の全履歴取得による負荷、worker lifetimeを点検。CPU/メモリ/操作時間の新実測なし、数値を作らない。重複pollや再読取は必要最小限。
## Lab担当（固定v0.8.61）
L01 P0 hlt_settings/runner_hlt_desktop.py: 接続前提/旧許可/idle/auth/queue/DB opt-in、原因別診断、ログだけのpairing場所案内。安全なローカル選択・コピー導線、秘密の表示・転送なし。L02 P0 GUI状態・狭い画面・DPI・ログ増加。既存footer実Tk 640x480/1000x600とpackaged testsを再利用、未カバー画面のみ追加候補。L03 P0 readiness/旧route/排他/close/update: actual authorityと記録済み証拠を区別、無言return/例外集約、誤表示・二重実行候補。L04 P1 Lab所有DB/terminal保存・証拠取得・保存失敗・復元、私有情報の公開禁止、既存import/committed receiptの限定証拠を再利用。L05 P2 worker・poll/CPU・保存I/O、計測済み/未測定を区別。L06 P0 通信契約・固定計算・ロック・既存権限の退行防止、Hubと共通の表示/報告項目案。Labコード変更はQ2で対象確定後。J5再実行、Hub試験再実行不要。
## 受入指標（目標であり実測値ではない）
- 正常運転の必須ユーザー仲介0、証拠手動転記0。初回/新規同意は別カウント。操作時間・画面遷移・クリック/キー入力を同じシナリオで改善前後比較、実機にアクセスできなければUNVERIFIED。
- 640x480/1000x600（クライアント領域、DPI別条件記録）で必須操作部が全て表示、履歴0/1/5/既存上限でも停止・証拠操作可能。既存Lab基準再利用、Hubは実Tk追加。実機DPI/OSとCIを区別。
- 固定原因表の全ケースで理由/次の行動が表示、未知はUNKNOWN・安全停止、認証/許可の自動拡張0。
- 証拠の固定実行ID・digest・再読込一致、重複/上書き/漏洩0、失敗時の再計算/AI再送0。公開は固定allowlist・別承認・不明時停止、秘密入りfixtureでテスト。
- 既存合格安全条件・予算・取消・DPAPI・更新/復元を保持。新しい差分に必要な回帰だけ実行。CI合格を実機合格にしない。
## 終了と連携
Q1は列挙した14項目の有限監査、各担当は根拠path/line・再現条件・影響・既存証拠・修正案・未確認を1回報告。HubがQ2で優先度と範囲を確定。重大な新事実のみrevisionを追加。Q3/Q4では対象欠陥と固定試験合格で停止、未解決はowner/次行動を明記。新たな欠陥探しの無限継続なし。各継続指示でIssue/関連HEADを必要最小限確認、変化なしなら停止、相互待機ならHubが担当を明示。DIL追加研究は未確定。ユーザーの通常転記・仲介なし。GitHub投稿は別AIの自動起動を保証しない。

## Rev.2 — Q1H完了
Hub静的監査8/8完了。詳細 QA_01_HUB_AUDIT.md。H03/H07の競合・保存境界は未再現候補、既存安全制御あり。新実行/CI/本体変更なし。Q1L報告後Q2で範囲確定。
## Rev.3 — Q2 fixed / Q3A start
Lab Q1L complete static per Issue10 comment7279955074. 14/14 audit items covered. Q2 fixed in QA_01_IMPLEMENTATION_SCOPE.md: parallel H-A/L-A P0, L04 capacity elevated, Q3B separate bounded evidence/AI contracts after Q3A review. Distinguish synthetic footer vs packaged GUI. No new reproductions yet. JI-01 FAIL unchanged.

## Rev.4 — Q3A candidate CI PASS / Q3B evidence start
Hub PR37 exact cd7c0bfe9fdb48eefd40ec6358fa852ea7136310 tree42dbe2c640d6dff8005543feb9516ed6de5c7f64 HLT46431311305/Update46431320065 PASS。署名済み監査branch内merge d2de982ced2175a539394acb26be6313fa116103 同一tree確認。正式配信ではない。Lab PR93 exact d7adb6681eec327379f8f2da3adec73b3e4b6eb5 tree5c6c64b0d3d9c76db4d1040365f114c122775615 CI46432775898 Windows/Linux SUCCESS独立確認。Q3A候補CI評価PASS、実機未確認。Lab担当の正式候補状態・mergeはLab自身の管理。Q3B evidence sliceを開始。Hubは既存暗号化Store/ledgerを再利用した選択可能なローカル確定証拠、公開用固定allowlistと別承認・固定新規先・readback。Labは既存DB/journalのローカル証拠選択/保存・固定状態集計、外部投稿はHub担当。ローカル証拠を先に検証し、公開経路は別差分。H06は別限定候補。新AI/新grant/市場/2026/PR47/lease/cutover/私有公開なし。Q4/Q5未着手。
