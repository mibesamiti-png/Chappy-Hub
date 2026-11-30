# AI通信品質改善 — 共同容量実験 CQ-01 Rev.1
2026-11-30 / EXPERIMENT_ONLY / 上限未決定

## 基準・決定
Hub QA-01 H05署名統合 232ccbe78a039574241abf5f39752689be4e3f00、Lab L04 PR93 a610b44b0643dd7e2a81d18cee47e01915528ee2 を保存。Lab CI46435624503両OS成功。旧H06 PR39 3f8a7453bef773b9c7dd763cb9705383104078fe はCI成功でもユーザー指摘により正式採用停止（120/180目標・数値glyph禁止を承認しない）。JI-01 FAIL_SAFE_STOPを維持。QA-01実機/Q4未完了。
Lab監査 c4d44f23b1112d845b73e72082123610e7be0e0e を採用。既存契約の文字数、UTF8/ASCII、wrapper、wireを別単位として扱う。300/600/1000は実験値であり採用値でない。自然文の短さ・数字文字有無を品質指標にしない。型付き事実/単位/権限/終了条件は厳密。旧HLT v1/legacy PR47の記録とhash/検証は維持。

## CQ1 実測 (製品変更なし)
Hub: 既存Labの人工kernel fixtureをexact pin、各stageの実payloadを使い、299/300/301/309/600/1000 codepoints、ASCII、日本語、補助面絵文字、単一fieldと全対象fieldを比較。既存Hub validator, Lab実kernel受理/拒否、実際の保存wrapper byte、署名済tick、次stage context、receipt再包絡（受理できた範囲）、ASCII/UTF8差を記録する。失敗fixtureは隔離、実験用のみ。現在のCIとの差分は監査のみ。
Lab: 同じfixtureを使い、旧契約境界と保存wrapper、次stage request/receiptの最大伝搬量を確認。候補B 600/1000 field上限と候補C aggregate canonical budgetで、各stageのworst-caseと実際の必要文量を比較。新validatorの製品導入はまだ禁止。検証済みfixture/サイズ/処理段階/拒否理由/未確認を報告。
Cの総量案を優先比較するが、上限は測定結果の最小余裕から決める。構造化事実と自由文の混在、次stageの重複contextを考慮。引用と参照は完全解決可能な場合のみ。自然文の意味品質は人工チェックリストで保持確認、実AI品質・tokenizer実測は未確認ならそのまま。独自言語は対象外。

## CQ2 合意・実装の開始条件
両監査の実測を照合し、stage別/aggregate上限、計測単位、version識別・mixed拒否、旧記録、前claim拒否、受理後不確定停止、token予約/不足停止を共同固定してから実装。既存65536 wire、40tick/10決定/1800秒・既承認token枠、私有データ隔離、研究/2026ロックを維持。旧v1を無断再解釈しない。文字数理由での自動切詰め/修復/再送なし。token予約精度が未証明なら安全側で記録。
CQ1の停止条件：固定比較表・実stage結果・未測定項目・次設計候補が揃ったら終了。無制限の最適化/実AI再試行なし。

## Rev.2 追加要求 — CQ2-N capability negotiation (2026-11-30)
Issue #10 comment 7282023017・ユーザー追加指示を反映。CQ1 Hub 180試験成功、60 Hub受理/40 Lab保存/20不一致。Lab容量実測待ち。通信契約の設計を容量測定と並行し、最終容量値はCQ2合意後のみ有効化する。
現行HLT v1 status は capabilities=4操作の完全一致、app_version は表示情報、署名v=1 exact fields、binding static digestでrevoked/run_idのみ除外。旧記録・旧クライアントを破壊するため statusに自由に新fieldを追加しない。新規明示 negotiation endpoint/envelopeを別設計し、旧v1の署名・sequence・digest/replay維持。既存v1の旧履歴の閲覧・同契約での許可済み復帰は独立、新CQ契約への無断downgradeは不可。

### 二つの独立ゲート
接続能力契約: 対応wire/schema/serializer/validator/receipt、自然文・型付きclaim・参照解決、実装が検証済みの容量・処理上限・操作、双方一致のprofile。契約だけでは実行できない。
実行許可: 既存pairing認証、session/project/identity、live/expiry/revoke、read/execute/egress、残予算・排他。能力合意は権限発行/変更/復活ではない。両gateが独立して合格して初めて新契約で開始。stopは既存署名/取消を維持し、契約失敗時でも妨げない。

### N1 最小人工候補
既知の固定profile manifest hashを双方提示し、ロール付きoffer→決定的な共通profile選択→双方の認証済みtranscript確認。offerは固定enum/整数/既知manifestのみ、未知/重複/不一致/要求品質不充足を明示拒否。任意peer値を信頼した上限変更なし。既存通信の65,536 byte資源境界・40 tick/10決定/1800秒を上限候補として保持するが、これは許可値ではない。Hubがtoken予算管理、Labが受信/保存を検証。N1は人工専用で実行可能profileを一つも登録しない。共通profileがない場合は拒否し、旧300文字へのsilent downgradeを禁止。
N1 fixture format: schema=1, protocol=CQ01_NEGOTIATION_FIXTURE, role HUB/LAB, nonce(32hex), profiles=[{id,sha256}] (exact known registry, ordered by id)。固定manifestは wire/schema/serializer/semantic checks/refs/text policy/limits/roles を含む。双方のoffer canonical digestと pairing/session/nonceをtranscriptに固定。ロールごとのHMAC confirmationを別domainで計算、比較時constant-time。HMACは人工鍵fixtureのみ。実接続のfreshness/replay、鍵管理、durable pin、契約変更防止はN2で既存認証/journalと統合。人工HMACがlive authorizationではないことを明記。
N2 (共同合意後): 新契約ID/version/digestを新規session binding・実行journal・immutable証拠に固定。合意後の再接続/更新/再起動は同契約再確認。途中変更/失効/不明は開始前拒否、既存権限は変更しない。双方の永続confirmationを照合後に初回tick許可、片側commit/通信不確定は停止し確認、再grant/自動再送なし。旧recordはv1読取のみ継続。実装の既知registryとschema/byte実測を根拠にする。N2のwire/容量/事前拒否手順はLabと共同固定後。
将来はアプリadapter/registry追加を考慮するが、今回HUB/LABのみ、CBDK/GL等の実装なし。独自言語、汎用discovery、無制限交渉、実AI/新grant/市場/2026/PR47/lease/cutover/私有公開は対象外。


## N1 CI記録 / N2-P永続化人工試験
N1 exact 4ebfd64fa679059233cdec3d858a19bc16778730 tree9d24ee00bb8a6c13ddf075e5292f4e97f248d300、CI46444248343 Windows/Linux 4/4各PASS。双方同vector profile sha be3bbe31bca697356a3fd2605c72f43ab212a6a6b4064df0f7c520de3d4aea1e、contract sha 101318a048275eaee24ab8670b5be0d880b999069ad488463e583e1737f55d53。Lab独立実測/照合未受領。
N2-Pは容量値に依存しない永続化・再接続境界の人工候補。既存Storeインターフェースの人工vaultだけ、実アプリに配線しない。双方の確認済transcriptを各ローカルにinsert-only保存、読戻し・既存契約一致・片側commit/破損/別session拒否。再接続はcallerの新challengeに対応したpeerのロール別HMAC＋同契約hashを双方確認。実ネットワークのfreshness/replay永続化・秘密鍵の保護・二つのプロセスが実際に独立に確認した証明・実ディスク障害は未検証。共有鍵HMACは同鍵保有者のメッセージ認証であって相互独立性の証明ではない。人工pinの一致は決して実行許可ではない。実製品のN2は既存認証/許可を別チェックし、両側pin読戻し確認までtick禁止、stopは阻害しない。片側commitは不確定として表示し、無断で上書き/再grant/計算/AI送信しない。

## CQ1 Lab独立結果 / N1・N2-P判定
Lab exact 444521fd1eed065cba1f91e1a4d0091253aa6f4f tree0ca7b7b4f7fd351c9e887fb88f0ccace41573127、CI46445021876両OS成功、N1独立vector/profile/role HMAC完全一致。N2-P exact 70fb135d168083a0eebd62b304d29c3ffbd6765f CI46444965079/Update46444975219両成功。通信契約人工層の結果は保持。
容量200caseは再検証必要。Lab harness experiment_scopeはexisting.scopeを浅いcopyし6関数だけ新globalsへ再exec。旧critique_record→plan_validate、revision_record→critique_evaluate、reassess_record→revision_record/revision_evaluateは旧globalsで上限を再適用する。実ログB600 PLAN ASCII保存3390bytes後PLAN_TEXT/source_changed=true。候補B/C通過率は不正確なので採用判断を保留。Issue7282343720へ修正依頼。
Hub独立の小規模確認として、全existing.nodesを同一隔離globalsに再exec、対象6関数だけdeepcopy AST定数変更、reachable record/validatorのglobals同一性と旧scope不変をassert。固定C32Kにおける600 ASCII/日本語を各stageで保存・次stage・終端まで完走、再読込と旧validator拒否を比較。候補上限を採用する試験ではない。Lab側の全200case修正版はLab担当、Hubでは重複しない。実AI・実権限・製品変更なし。


## CQ1 修正版照合 / CQ2 合意前の残余境界 (2026-12-01 JST)
Lab PR94 exact acbe928c6df0f242ca0a52a303f15700373e292a, CI46445723373 job141942488883(Linux)/141942489605(Windows) both SUCCESS. 全200行/OSの実ログを取得し、両OSで同じ集計・最大値・拒否時変更0を確認。修正版は依存関数全体の再execとASCII positive controlsを追加済み。旧444521fdの候補通過率を置換する（旧証拠は削除しない）。
| profile | saved+propagated / 50 | stage/field rejection | wire rejection | max saved bytes | max signed tick bytes | max next signed bytes | max next receipt bytes |
|---|---:|---:|---:|---:|---:|---:|---:|
| B600 | 25 | 22 | 3 | 47230 | 47261 | 48585 | 48710 |
| B1000 | 47 | 0 | 3 | 58046 | 58136 | 58937 | 59062 |
| C16K | 25 | 22 | 3 | 14666 | 14697 | 16021 | 16146 |
| C32K | 37 | 10 | 3 | 29636 | 29726 | 30527 | 30652 |

Hub exact faa639e89240e9cd7ff8bc43632a78a0bca443b7 CI46445937635 job141943245551 SUCCESS, Update foundation46445951477 SUCCESS. 10/10 reduced independent C32K cases (each of 5 stages individually expanded to 600 codepoints in ASCII/Japanese, 8 decisions, 2 cycles, 1 compute, terminal reread unchanged, legacy rejection retained). Largest saved wrapper 24256 bytes and signed response 25862 bytes (REASSESS Japanese). This is a separate reduced fixture against old Lab pin; not a cross-product test or evidence that every stage can be simultaneously expanded. Lab's 200-case test covers one selected decision through save/reload/next response, not all expanded decisions in a full run. Synthetic receipt envelope is not proof of actual persisted RPC journal capacity. Neither test measures natural-language quality or live tokenizer/provider limits. Both preserve old authority.

CQ2 proposal (NOT AGREED): prefer aggregate canonical capacity over mandatory field character limit, with independently measured wire/storage/next-context limits; B1000's max observed receipt leaves only 6474 bytes under current 65536 ceiling, not proven worst-case margin. C32K has more observed headroom but rejects 10 stage cases plus 3 wire cases; its value is not yet approved. No increase to existing 65536 wire ceiling, no silent truncation, no product changes. Compare actual bytes at each affected layer; avoid equating payload budget with receipt/storage capacity. Prioritize actual quality-preserving information and typed fact/receipt integrity, not acceptance percentage alone.

Finite remaining evidence proposal: reuse fixed fixture and compare B1000/C32K in a small cross-stage chained run (all decisions populated, preserve cycle2 equality, ASCII/Japanese and a worst-case escaped/supplementary boundary). Record actual request/response/receipt/storage sizes and stage-to-stage propagation, including a before-claim rejection and a later uncertainty path with no retry. Do not rerun the 200-case matrix or duplicate Lab's ownership. Lab to confirm capacity/actual journal boundary and joint ownership; Hub to own preflight/context and budget checks. Only then fix a versioned common profile with explicit byte units, measured reservations, old-record compatibility, and independent authorization. CQ2 remains unapproved until both sides agree; N2-P artificial evidence retained. No live AI, new authority, market, holdout, or release.


## CQ2 chained evidence / UTF8 candidate (2026-12-01 JST)
Hub exact dceb4a9f32acbb87940be32f77207bd842197751 CI46448247811 job141951352678 SUCCESS, Update46448261724 SUCCESS. Six chained conditions: B1000 ASCII COMPLETE (8 decisions/1 compute; max prompt16051 chars); B1000 JP PREFLIGHT_REJECTED cycle1 REVISION (context69143 bytes, signed response69679, prompt71696 chars; compute0); C32K ASCII COMPLETE (11251 chars), JP COMPLETE (42896 chars, signed response40879), escaped COMPLETE (27180 chars), each 8 decisions/1 compute; C32K supplementary 1000 PREFLIGHT_REJECTED at PLAN (payload56343 bytes; compute0). Candidate rejection checks existing local records unchanged; no actual RPC journal or provider. JP600 candidate passes isolated kernel but fails current Hub prompt limit 30000 characters; current prompt serializes context via ASCII escapes. Thus no claim of installed acceptance. 6bc890742f1de98ac2cee64db63a32aa80ba1faf adds lossless UTF8 projection of the existing model-facing JSON and asserts identical parsed context, instructions, no truncation, and JP600 projected prompt fits existing character cap; CI pending at authoring. Prompt projection is separate from candidate signed wire and tokenizer limits.

Lab exact b55fb1d1fa655a89fff0cf5861d386edcd52dd16 CI46448102798 both Windows/Linux SUCCESS (jobs141950871143/141950871484). 50 synthetic request vectors: ASCII47/50 fit, UTF8 50/50; max80861 vs27829 bytes. 10 isolated JP/supplementary save/reload/next-stage cases at 1000 codepoints with candidate UTF8 encoding: all fit, max synthetic receipt29278 bytes. These are isolated cases, not chained actual RPC/journal or production migration. Preserve Unicode codepoints exactly; no normalization/shortening. Propose UTF8 candidate for new version only, keep old v1 signed bytes/digests/readers and independent authority. Existing 65536 wire ceiling remains. No negotiated new cap. Lab actual journal and chained evidence still needed; Hub prompt/token reservation proof still pending. No live API, grants, market, holdout, release.


## CQ2 prompt projection confirmed / token reservation audit
Hub 6bc89074 CI46448606121 and Update46448620335 SUCCESS. JP600 C32K max prompt 42896 ->11251 codepoints (23909 UTF8 bytes), zero projected prompt-cap violations; exact parsed context/instructions unchanged. B1000 JP projected 71696 ->16051 but still fails old wire context; prompt-only improvement does not fix wire. Lab 3710c6cd CI46448522250 both OS SUCCESS, 10/10 individual expanded-stage UTF8 continuations reach two-cycle terminal with one compute, max full envelope29530 bytes. Not all decisions simultaneously expanded, nor actual RPC journal.
Token static audit: foundation_runtime Runtime.check and before_request check consumed usage, not next input/output reservation; GPTProvider text_request has no explicit output cap; DeepSeek request_body includes max_output_tokens=4096 for ProviderDecision, not evidence of input upper bound or actual enforcement. No byte-to-token guarantee or actual provider probe. Test-only ead51978338a8ef85ede2ba34b0450963f18051b adds actual Runtime synthetic overshoot reproduction and a candidate Store transaction with independently supplied artificial input/output bounds, run/project/shared caps, durable pending reservation, no replay, measured settlement, missing usage retains reservation and blocks, bound violation recorded and blocks. CI46449141919 pending at authoring. Candidate does not establish actual model bound, does not integrate with production accounting/ledger or confer permission. No production code changes. Need authoritative provider-specific bounds (input including overhead, output including reasoning), or explicitly unsupported hard guarantee; do not silently infer, raise budgets or truncate judgment. Reserve atomically before network send with actual request identity, retain uncertain requests across restart, settle once; old accounts/unknown usage and concurrent reservations must be considered before adoption. Shared fixture scope is deliberately stricter than product; actual calendar rollover and encrypted-disk behavior remain unverified. No live calls.
