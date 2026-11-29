# DeepSeek・共同開発 初期候補

基盤PR #9 (92ff41432707108315724752dfe9bc39144d38fe) から分岐。PR #9、main、公開版、開発版更新マニフェストは変更しない。

- DeepSeek Responses 接続、UTF-8、SSE、モデル・推論強度、出力上限、API報告利用量、残高取得。既存Provider型契約と構造互換。推論前後の利用量フック。
- 独立日本語接続GUI。APIキーはマスク付き入力欄と貼り付けボタン。今回は保存しない。送信前に有料推論1回を承認。最大出力512。失敗時の自動再送なし。通信中停止は次の受信境界まで遅れる場合がある。
- 共同開発の初期関数: 2参加者で案→レビュー→改訂の最大3回。毎回送信先・送信本文を明示承認。会話履歴やツール権限・資格情報を自動共有しない。実AI同士の通信は未検証、現段階は人工コールバック。共同作業のツール呼出し・履歴保存・並列GUI統合はまだ未実装。

次: DPAPI別保存、料金算定/共有予算、ツール形式変換（DeepSeekのfunction schemaとreasoning再送規則を確認）、画像入力、基盤GUIのプロバイダ選択、実AIによる有限レビューの検証。AI生成コード実行の隔離未導入を維持する。

公式仕様: https://api-docs.deepseek.com/api/create-response/ と https://api-docs.deepseek.com/guides/responses_api/ 。

実機試験: リポジトリのルートで python dev_deepseek_probe.py。APIキーを貼り付け、残高確認、Flash/noneで1回送信。ユーザーのキーや残高はCIに渡さない。

## Dual Lab candidate 2

Previous CI 46206684941 passed 5 tests per OS. Added GPT adapter using saved SIWC account and existing transport; dual Japanese GUI, four modes, per-transfer approval, bounded review, optional DPAPI key storage at deepseek-lab-key.dpapi, balance, reported usage and dated estimate range. Shared desktop.lock prevents simultaneous GUI sessions; close legacy CLI probes too. History is in memory per provider/model, no existing conversations imported. Review uses no tools or hidden context. DeepSeek output max 1024; GPT uses existing SIWC limits. No strict monetary reservation yet, pricing range is not billed amount. No retry. Image input, tool integration, foundation GUI integration and actual live pair remain pending. Official pricing https://api-docs.deepseek.com/quick_start/pricing/ checked 2026-11-29. Start using existing Windows Python/pywin32/PyJWT environment: python dev_ai_collaboration_lab.py. Confirm balance first, then single Flash/none, then load GPT and choose review. Never paste keys into chat or test logs.

## Live report and legacy compatibility

User confirmed launch, DeepSeek SSE Japanese output, API balance USD 1.99, usage 15 input / 39 output / 0 cached / 0 reasoning, cost range, and GPT catalog retrieval. Joint run failed with generic unexpected error. Source comparison confirmed old desktop SHA 636476b defines infer_once(session, request), whereas foundation transport accepts on_delta/stopped. Previous install list omitted transport update; likely TypeError before GPT request (not confirmed by live stack). Adapter now checks callable signature before sending and uses one legacy call with final-text display if necessary, without retry. GUI reports active provider/stage and exception class only, no raw unexpected exception or traceback. Added legacy signature and no-retry regression tests. Shared transport and foundation PR untouched. Live joint run remains pending. Legacy transport cannot stream deltas or cancel within the HTTP request; stop remains between requests.

## Live success and configurable dialogue

User reported live GPT→DeepSeek→GPT completed 3/3: GPT 119+119 and 542+140 tokens (920 combined), DeepSeek 214+228 (442); both reasoning counts are subsets of output. DeepSeek peer identified median float return and empty-input exception; GPT incorporated them. No actual code execution. Legacy compatibility CI 46207926163 succeeded. New candidate: review/discussion 2–10 alternating responses, optional participant roles, final synthesis, per-send approval maintained. Separate DPAPI ledger records attempts before invocation and reported usage/cost range; pending or unknown attempts shown as unknown, not billed facts. No plan percentage guess. Optional encrypted archive records task and each completed response; latest run can be viewed; no automatic replay. Prior live results not backfilled into local ledger. Single GUI lock, no arbitrary tools, no automatic retries. New tests and user PC verification pending. Ledger/archive have finite capacity and stop rather than silently delete. No foundation PR changes.

## Workbench layout

Previous configurable dialogue CI 46209352221 passed both platforms. User requested original chat list and separated usage/logs. Lab now uses tabs Chat / Usage / Run log / Connection settings; persistent named conversations, name search, rename, draft restoration on switch/close, code-copy, independent provider/model replay, saved joint responses and opt-in legacy GPT transcript copy (read-only original; imported messages not sent automatically). New DPAPI file collaboration-chats.dpapi; old conversations.dpapi unchanged. Existing archive and usage vault retained. Logs are transient; usage and completed messages are durable. No automatic cross-provider replay. Foundation PR #9 still separate: its project/tools/scheduler/update GUI remains intact but not yet integrated into Lab. CI and live GUI verification pending.

## Integrated candidate

Previous GUI CI 46210237570 succeeded 12 tests each OS. Added new launch entry and FoundationApp subclass: dedicated DeepSeek text conversations through shared scheduler and Runtime, separate detailed usage window, and same-process collaboration workspace available when all foundation jobs have finished. Existing foundation sources and PR unchanged. Shared history compatibility requires explicit provider guard in legacy foundation before permitting legacy use of newly-created DeepSeek chats; see guide. Candidate update disabled; Lab budget/history remain separate; no DeepSeek tools, image input or generated execution. New integrated package and foundation regression CI pending. Real GUI/API regression still required.

Follow-up: integrated-conversations.dpapi is initialized once from the original store without modifying it; copied incomplete runs are read-only and cannot resume. No automatic synchronization. Old GUI never sees new DeepSeek conversations, preventing misrouting. Lab imports only the original store. Other foundation windows must close before opening Lab. Original update channel remains disabled for this candidate.
