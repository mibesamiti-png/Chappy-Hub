# Chappy Hub 統合版 v1.0 開発ロードマップ

## 最新方針：知能基盤と並行開発
2026-11-29: [MEMORY_ROADMAP.md](MEMORY_ROADMAP.md) と [MEMORY_SPEC.md](MEMORY_SPEC.md) を追加。H/HLT/D/Mは独立管理。HLT-04の実AI限定人工2サイクルは合格済み（実機証拠の限界は報告書参照）。H08/H09の主要実機動作の証拠として再利用し、未確認条件まで閉じない。HLT05/06/07、UX-01と本体残条件を維持。Lab側の研究環境はLab担当。M0監査からM1のローカル短期メモリ候補へ移行。既存Store/Runtime/会話/台帳/権限を再利用。互換性破壊・新規API・研究解禁なし。候補CI待ち。
Revision 1 | 2026-11-29 JST | 統合開発ブランチ限定
旧ブラウザ版 ROADMAP.md は保存する。本書は統合版の進捗・引き継ぎの正本候補。
既存 INTEGRATED_GUIDE.md、FOUNDATION_GUIDE.md、SIWC_DIRECT.md、Trading Lab UX-01 を継承し、権限を拡大しない。

## 目的と完成定義
GPT・DeepSeekを選択・協働させ、登録したプロジェクトの有限開発ジョブと外部研究ソフトの固定処理を、初期設定・必要な範囲承認後にユーザーの仲介なしで実行・検証・保存・終了できるWindows用の汎用基盤。
v1.0 は実用的な限定範囲の完成。任意コードの無制限実行、任意外部サービス接続、全プロジェクト対応、科学研究の成功・利益、2026年封印解除は完成条件に含めない。学術研究の許可はTrading Lab側の別ゲートであり、未成立ならロックしたままHub完成可。
実装数・CI件数は完成の代替ではない。

## 現時点
- 最新実装: 565c9008c857b584ce8fc14dfd016d0e605c5a10、CI 46234610348 Windows 125 PASS / 0 FAIL / 1 SKIP、Linux成功。
- 配信済み Rev.15: manifest commit 1e4fbf619ed98ec8a0a0bdf68e0f378036154e2b、実装 c17074b48a4831ce8eeb9a1174d5f144f6940288。Rev.16を配信（固定実装 565c9008c857b584ce8fc14dfd016d0e605c5a10、CI 46234610348）。
- 実機の確認済み範囲: Rev.3ユーザー報告の固定共同開発fixture PASS（GPT→DeepSeek→GPT、実ローカル操作3件、要求6、利用量不明0、ファイル一致）。Rev.5ユーザー報告で更新・表示改善。最新GUI、実GitHubの連続開発、実自律研究、Windows Docker、無人更新再起動は未確認。
- Trading Lab PR47: 3セッション12人工結果のPASS報告、Hubが送った証拠ではない。最新起動時報告は選択DB・人工保存記録・完了ID PASS、pyarrow/exchange_calendars NOT_INSTALLED、元Work同一性 UNVERIFIED。CTL-001 BLOCKED。
- Trading Lab PR74の継続枠候補（最大24追加）は既存12件を保存する。D4正式なRunner接続・許可確認なしにHubの上限を増やさない。

## 固定12ゲート
PASS-LIMITED = 記載された限定範囲の実機報告あり（独立監査ではない）。
CI = 実装・自動試験の証拠あり、最終実機受入は未達。
OPEN = 完成条件を満たす実装または統合が未達。
全ゲートは下記の受入条件を満たした後だけ閉じる。限定実機2件、CI候補7件、OPEN3件。実装段階9/12 (75%)、限定実機確認2/12 (16.7%)。工数・残日数・全機能完成率の推定ではない。

| ID | 項目 | 状態 | 現在の証拠 / 残りの受入条件 |
|---|---|---|---|
| H01 | GPT・DeepSeek接続/会話 | PASS-LIMITED | 固定実API fixture。対象モデル・認証・使用量を維持。最新配信で回帰確認 |
| H02 | ローカル/GitHub操作 | CI | スコープ、差分/backup、読戻し、保護branch/Draft。実GitHub読み書き・不確定停止を人工専用branchで確認 |
| H03 | GPT→DeepSeek→GPT共同開発 | PASS-LIMITED | Rev.3 固定fixture実機PASS。最新版で回帰、個別承認不要の限定経路はH05/UXで判定 |
| H04 | 共通実行/予算/排他/停止 | CI | Runtime/Scheduler/日別予算・履歴。実複数プロジェクトの排他/停止・利用量不明で安全停止 |
| H05 | 実用有限ジョブ列/再開 | CI | v1/v2、SHA/JSON/構文/標準出力、境界再開、重複拒否。実APIで複数ジョブと停止→再開、再実行0を確認 |
| H06 | Python隔離・自動デバッグ | CI | Linux実Docker fixture、固定修正ループ。Windows Docker実機・失敗修正→測定PASS、ホスト非共有を確認 |
| H07 | GUI・履歴・配信/復旧 | CI | Rev.5ユーザー表示・更新報告、後続GUI/更新CI。最新Windows起動、保存状態、正常更新/再起動/rollback、使える進捗画面を確認 |
| H08 | 外部ソフト双方向接続 | CI | Trading Lab固定PR V2、読み取り・送信経路、D4模擬。正式Runner継続枠・実許可でHub自身の実往復を確認 |
| H09 | AI自律研究・開発サイクル | CI | 既存人工計算2サイクル8件・模擬AI2回、永続記録。実API・実Runnerで2サイクル、数値照合・停止・報告を確認 |
| H10 | UX-01正常運転/引き継ぎ | OPEN | 一括承認と保存済みパス/認証は部分実装。通常操作0、同一許可で更新/再起動/引き継ぎ、枠維持、曖昧な処理は停止、実測で証明 |
| H11 | 実用プロジェクト接続/私有成果 | OPEN | 既存Workspaceを再利用。承認済みローカル成果の限定入力/評価/実行adapterを実プロジェクト1件で受入。公開・外部AI送信は別許可。Trading Labの科学研究はD3/D4/D5と許可成立までロック |
| H12 | v1.0受入・配布 | OPEN | 全ゲートの証拠を固定コミットで統合、回帰、更新/復旧、操作数、未対応範囲、導入・停止・引き継ぎ手順。既存のmain/旧更新chを変更する場合は別途決定 |

## 実装済みパラメータ（既存コード/ガイド基準）
| 対象 | 現行値 |
|---|---|
| 共通Budget既定 | 3ターン / 12要求 / 600秒 / 100,000トークン / 30ツール / 間隔1秒 |
| 同時実行 | 初期1、設定1–8、同一プロジェクト直列、GitHub書込排他 |
| 共同対話 | 2–10回答、共同開発は3工程 |
| 開発ジョブ列 | 最大5ジョブ、各3工程、要求12/ジョブ、ツール10/ジョブ、全体900秒/100,000トークン |
| v2ファイル | 指定単一成果・64KiB、1書込/ジョブ、指定読取最大8パス、4測定方式 |
| 指示書監視 | 30秒間隔、最大10回、発見後停止、実行別承認 |
| 隔離Python | 64KiB、1–60秒、256MiB、1CPU、32PID、16MiB tmpfs、出力各64KiB、ネット/ホスト共有なし |
| 自動デバッグ | 最大4実行、最大3修正要求、300秒 |
| 統合版更新 | 既定OFF、10分間隔、idleのみ、固定commit・SHA/rollback |
| Trading Lab旧V2 | 3×4、累計12件、固定PR47、100コメント未満。消費済み |
| Hub人工単発 | 4件/600秒 |
| Hub限定自律 | 残枠内最大2セッション・8件・GPT2回・1200秒 |
| 自律報告保存 | 20履歴、送信意図台帳は別保持 |

上限は利用可能なAPI枠や実行時間の保証ではない。変更は根拠・承認・必要性を示すこと。

## 優先順（新規機能の無限追加を避ける）
1. P0: H07/H10 — 最新配信の実GUI起動・正常更新・復旧と、UX-01実機受入経路を整える。既存の自動検証を再利用、ユーザーのログ貼付や手動反復を前提にしない。
2. P0: H02/H05/H06 — 一つの実用開発fixtureで実GitHub/共同開発/測定/境界停止再開をまとめて確認。Windows隔離は使用許可・既存環境が確認できる範囲。
3. P1: H08/H09 — Trading Labの正式継続grant/Runner実装と共通契約を再利用し、Hubからの実往復、2人工サイクルを受入。既存12件をリセットしない。新しい許可がなければ安全停止。
4. P1: H11 — 汎用実用プロジェクト1件を限定受入。既存ローカル権限・成果を再利用。実市場の学術研究はCTL-001等の別ゲート成立後のみ。
5. P2: H12 — 全体受入・配布・引き継ぎ固定。未達事項のある機能を完成扱いしない。

## 引き継ぎ固定事項
- UX-01: 正常経路の必須ユーザー操作0件、初期設定/新規承認とは区別。既存有効許可・認証・成果を再利用し、失効/取消/予算をリセットしない。必要な承認は省略しない。
- 旧main/recovered-update-channel/基盤更新chは維持。統合ブランチのみ。検証済みSHAをmanifestに固定しCI後配信。AI自己申告と観測証拠を区別。
- Trading Labの市場/2026封印・CTL005 no-go・売買禁止。任意のリポジトリ変更や実データ公開は行わない。
- 引き継ぎでは最新HEAD、manifest、CI、実機証拠、ゲート状態、次の優先作業を確認。ユーザーに再説明させない。ロードマップ変更は根拠と差分を記録し、勝手に完成条件を拡張しない。

## H07/H10 開発記録（次候補）
Rev.16配信済み。GitHubの対象repo/branch/PR baseを保存・復元し、トークンは既存DPAPIを再利用。送信/書込み許可は復元しない。更新直前の固定SHA・版・私有状態のdigestを暗号化Storeに記録、次回GUI初期化時に21ファイル・版・会話/下書き/プロジェクト/実行記録/予算等をローカル照合して最大20件保存。同じ不一致manifestの自動再試行を拒否。起動後の照合は実際の無人再起動やAPI復元を証明しない。Rev.17候補で新規記録開始のため、旧版からの初回更新には旧版側intentがない。実機未確認、ゲート状態は変更しない。Trading Lab変更なし。

更新証拠は同一インストール先のローカル識別子にも結び付け、別インストールの起動で消費しない。不完全なGitHub対象入力は従来の有効設定を保持し、更新自体を妨げない。

## H05/H02 開発記録
Rev.17配信済み（b266453b688844b3d63462a6c4fea9d377276548、CI 46236034996 Windows129 PASS/1 SKIP、Linux成功）。連続ジョブは各工程開始・完了判定で保存済みPASS成果の現行SHAを再照合し、変更検出時にneeds_reviewで停止。歴史的測定は保持、再実行なし。GitHubの任意報告は固定元SHA・ジョブ番号・測定状態に縮小し、私有パス/ログ/AI応答/ソースを送信しない。別途承認、既存報告上書き禁止、読戻し確認。実機未確認。ゲート数は変更しない。

## H02/H05 実機受入準備
Rev.18配信済み（d1aefe0cb81cd11b180e968645a2836f4a8fb044、CI 46236423264 Windows131 PASS/1 SKIP、Linux成功）。既存固定人工v2指示書のcommit/blobを検査し、専用空フォルダを登録・取得するGUI入口を追加。初期設定と実行一括承認後、2ジョブ6工程を既存Runtimeで実施。実行記録、書込・読戻し、前ジョブの参照、レビュー読取、最終SHAを受入証拠として保存。GitHub書込みなし、Python構文のみ、実GUI/実API未検証。新たな実機実行や支出の承認ではない。H02/H05/H06ゲートは未閉鎖。Trading Lab変更なし。

## H05/H10 固定受入の中断再開
Rev.19配信済み（349f3f70d41c61f74ba4ca82c4015a4ca0c28772、CI46236999449 Windows132 PASS/1 SKIP、Linux成功）。固定人工受入でのみ第1ジョブ後の試験用checkpoint停止を事前承認し、既存Runtimeの保存状態を読み直す。同一実行ID・Control・予算・scheduler予約を保持。ユーザー停止・境界停止・曖昧な結果は自動再開しない。保存済み成果と残入力を既存validate_batch_resumeで照合。実機試験未実施、プロセス再起動ではない。ゲートは維持。

## H12 保存証拠の集約
Rev.20配信済み（22ca33f5d3c10052f9ae7a7471d2ac4fd1152a3c、CI46237356479 Windows133 PASS/1 SKIP、Linux成功）。固定実機受入の各API要求IDを既存暗号化利用量台帳と結合し、GPT/DeepSeek・モデル・要求数・トークン集計・不明件数を照合する。研究進捗画面から保存受入証拠を表示。旧記録や外部報告だけで合格させない。ローカル保存の照合であり独立外部証明ではない。実機・現時点の成果再測定・Windows Docker・GitHub書込み・再起動未確認。正式9/12維持。Trading Lab変更なし。

## H06 隔離Pythonの受入経路
Rev.21配信済み（5c96d058f9bcf134217dc69869323ebbb8aacd1c、CI46237793428 Windows135 PASS/1 SKIP、Linux成功）。固定既存docker-fixture-02（同一commit・固定blob）を既存連続開発GUIで再利用。人工専用フォルダ、GPT/DeepSeek/GPT 3工程、承認済みCLI/ローカルイメージの隔離probe、終了コード0・標準出力10改行の独立測定、実ファイルSHA・レビュー読取・使用量照合を保存。ホスト直接実行・自動イメージ取得なし。Linux既存実Docker試験に正誤出力比較追加。Windows Docker・実AI・実GUIは未確認。自動修正受入は残る。正式9/12維持。Trading Lab変更なし。


## H06 固定自動修正受入候補
既存の隔離Python画面に固定人工NameError→AI修正→隔離再実行（2回、修正要求1回）を追加。既存の個別承認・隔離・予算を維持。出力・終了コード・ソースSHA・利用量台帳を照合し、限定受入証拠を保存する。Linux実Docker試験には模擬修正応答の往復を追加。実API・Windows実機未確認、CI確認前、配信変更なし。正式9/12維持。


## H06/H10 固定人工修正の一括承認候補
前候補 ab67c0cf の Windows/Linux CI 46238976939 成功。固定人工NameError試験のみ、事前の隔離検証後に1回の実行枠承認で開始→修正API1回→再実行を行う。3操作の順序、固定入力とログから生成した修正プロンプト、イメージ、SHA、修正後の単一print算術式（2,3,5）を照合。範囲外・不明利用量・停止・異常は拒否。通常デバッグは個別承認のまま。許可を保存/再利用しない。実機未確認、新CI確認前、配信変更なし。正式9/12維持。

共通Runtimeはリクエスト上限到達後にローカルtoolも停止するため、内部枠は2のまま固定経路のbefore_requestで1回に制限。Linux実Docker回帰でも一括承認ゲートを通す。共通Runtime変更なし。

Rev.22配信：固定実装 f72d0f03808511eee2607c9bf6e4ddfcf105b9da / CI 46239264209 Windows139 PASS/1 SKIP、Linux成功（実Docker回帰含む）。H06/H10の実機受入は未確認。正式9/12を維持し、次は独立HLT連携ロードマップを開始。


## HLT本体組込候補（2026-11-29 JST）
H01〜H12は実装/CI 9/12（75%）、限定実機2/12のまま。HLT_DESKTOP_ACCEPTANCE.mdとHLT_ROADMAP.mdで連携の設計・組込・CI・配信・実機を別管理する。既存Store/Scheduler/Runtime/認証/モデル/利用量とGUIへ結線し、旧Rev.22更新器の対象一覧を維持した同梱方式を採用。新規実行許可・AI送信承認は付与していない。D3/CTL-001は独立して未解決、実機受入をCIで代用しない。

## Final integration delivery gate (2026-11-29 JST)
This section supersedes candidate/pending descriptions below.
- Hub PR11 merged to the existing integrated channel. Payload source d90922177b4e71e23bf1c95cef3ba75f6832f52e has exactly the tested 64dd9f6c24367d69f25a7931654849d78a627800 tree. HLT CI46246249825 and foundation CI46246254311 succeeded.
- Lab PR79 merged and signed at 175fee5d6e79379161147549e573a7634eccbabe, author mibesamiti-png, verified signature, tree exactly equal to tested 02118e9bfb8342202477559edf1b043312613ae6. v0.8.50 is in the existing signed source channel. CI46246245452 succeeded on Windows/Linux.
- Windows CI: Hub integrated validation 139 PASS / 1 Docker skip; HLT unit/desktop 25 tests (24 PASS plus DPAPI separately exercised); two cross-repository scenarios PASS, including actual BoundRun/Scheduler, 2 cycles/18 ticks/8 fixture decisions/1 fixed calculation. Real DPAPI primitive -> Hub unprotect/strict pairing test PASS. Linux integrated 135 PASS / 5 platform/isolation skips; HLT and both cross scenarios PASS.
- Lab CI: 301 runner ZIP tests, 6 artificial Parquet tests, 11 selection/OHLCV tests and 3 real Tk layout/full packaged startup tests per OS, all successful. This is CI acceptance, not an installed user-PC run.
- Hub Rev.23 publication retains the deployed 21-file update contract, pins the above immutable payload and SHA256 values, and includes reviewed HLT code in existing delivered integrated_ui.py. No old channel or authentication settings changed.
- Existing PC evidence refreshed read-only: saved v0.8.49 startup reports have selected DB / pilot receipts / 4 completed IDs PASS, original registry / exact protocol revisions / independent agent UNVERIFIED. Base SQLite/NumPy/pandas PASS and PyArrow/exchange_calendars NOT_INSTALLED; dedicated Parquet/calendar/artificial pipeline remain RECORDED_PASS. These are saved evidence, not new scientific execution or proof of original Work identity.
- Installed initial grant/pairing/egress setup, latest update/restart restoration, actual GPT/DeepSeek decisions, installed 2-cycle execution and UX-01 acceptance remain OPEN. Routine user requests in this Work: 0. No new grant, real AI request, private research disclosure, PR47 command/plan, market/2026 access or schedule.
- Three roadmap states remain separate: Hub 9/12 implementation/CI (75%) and 2/12 limited PC evidence; HLT 2/8 design acceptance, 0/8 installed acceptance (implementation reference 62.5%); Lab D0 closed and other required D gates partial, D3/CTL-001 BLOCKED, D6 locked.
Next: verify automatic installed application update without owner relay; initial finite execution and exact AI/egress consent must be explicitly approved before live acceptance. Do not rerun completed scientific work or treat CI as installed proof.

