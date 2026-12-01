# CQ02 installed acceptance recovery / UX-01
2026-12-02 JST. Owner requested development preparation after real installed failure. Hub Rev36 b29094c3aa69bd78acbde894deb873c23770f8cf, Lab v0.8.62 0a71037a1b62ca5760c4d95e54888f92f6cf8b12 are the published baselines. Do not overwrite either channel during development.

## Observed and verified
- User PC screenshots show both versions installed, Lab "v2 取消済み / 保存結果保持", Hub HLT_LOCAL_ERROR, zero confirmed contracts, empty GPT selection, DeepSeek flash selected. No new real AI trial established.
- Earlier reported missing v2 file was partly a confusing copy-path workflow; user subsequently copied a v2 path. File contents and completeness not independently verified.
- Lab released code fixes root to hlt_v2, returns for SETUP_STOP; no independent new trial route. Issue Lab #97 owns recovery.
- Hub released file picker defaults to legacy v1; "初回接続を設定" handles both setup and reconnect. Current contract/AI confirmation sequence requires Hub -> Lab -> Hub and repeated file selection. Readiness conflates old strict policy blockers with explicit reported-usage route; broad HLT_LOCAL_ERROR hides actionable stage. GPT model catalog/selection not available in screenshot; cause not established.

## Scope / ownership
Hub owns UX-R1 (connection diagnosis and explicit v2 choice), R2 (one guided local connection session with signed peer readiness), R4 (joint acceptance). Lab owns R3 (fresh trial after verified revocation; pairing path and status), separate branch/PR and independent release review. Coordinate through Hub Issue #10 and Lab #97. Reuse existing v2 control/data protocol and protected local state; if additional read-only status is necessary, agree exact schema and compatibility before modifying either side. No broad new research features.

## Required behavior
- Prefer v2 for new connections; retain explicit legacy option and exact filename checks. Clipboard path may be used only via user action; show sanitized status and selected protocol, never plaintext key or token. No blind directory search or automatic use of previous pairing.
- Separate connection setup (no execution authority), peer readiness (signed current identity/contract and authorized expiry), local provider readiness (authenticated GPT catalog, selected approved model, DeepSeek identity), and finite consent. Display actionable missing condition and exact next action; do not show a stop/cancel button as the normal continue path. No automatic trial on startup/update.
- Once a fresh pairing is selected, reuse the already verified pairing identity/contract in the same guided session; do not require repeated file picker merely to recheck readiness. Reauthenticate when required; bound status checks, no replay of mutations or indefinite polling. Old/canceled/partial pairing fails closed, never silently falls back to v1. Reopening or restarting can only restore connection context, never infer or renew consent.
- Lab must support a genuinely new pairing after independently verified prior closure. Previous trial directory, IDs, revocation, results, evidence remain intact. Partial/corrupt state review-only. Shared DB remains at original location. No manual delete/rename. New trial is not reactivation.
- UX target: one pairing selection per new trial, zero repeated configuration for normal run, no manual file editing, no repeated model selection if verified approved selection remains available. Initial deliberate user actions for local pairing and independent execution consent remain mandatory; zero routine operations is not zero consent. Determine exact number of actions empirically; do not promise zero clicks.
- Explicit reported-token threshold consent remains distinct from strict hard cap. Use previous approved GPT-6-Sol/DeepSeek finite scope only when selected and confirmed; maximum 30 minutes, 2 cycles, 40 mutations, 10 AI judgments, 30k reported-token stop threshold with final response potentially exceeding; earlier expiry wins. Preserve response before next action, no new send after stop. No real AI while fixtures run. No market/2026/private data/real trades or new broad authorization.

## Acceptance gates (finite)
G0: baseline and plan frozen, Lab #97 coordination, no live egress. 
G1: Hub packaged desktop fixture: v2 default, v1 explicit, canceled/invalid file diagnostic, empty GPT model or unauthenticated provider blocks actual launch; contract-only setup independent of GPT; no grant/send on cancel; no repeated chooser for readiness; close/cancel stops wait.
G2: Lab fixture: canceled setup-only and canceled executed trial -> new independent root and pairing; old bytes preserved, restart selects newest, prior evidence accessible, partial/active/ambiguous trial refuses; no implicit execution.
G3: Independent integrated Windows/Linux synthetic HTTP + actual packaged GUI mock: cancellation -> fresh v2 pairing -> contract -> peer approval -> Hub explicit finite approval -> two-cycle completion using mocked provider transports. Verify full positive installed host path, original accounting/expiry/stop/no-replay guards and all ordinary regression suites. Record actual required actions; no GUI timing-only assumptions.
G4: candidate manifests exact allowlists and hashes, signed publication after separate owner approval. Real PC acceptance only after explicit finite authorization; record installed versions, sanitized logs, counters, terminal result, no private data. If blocked report exact stage and preserve state. Stop expanding scope after passing gates.

## Non-goals
No protocol redesign absent demonstrated need, no reset of prior trial, no weakening consent, no market or holdout, no unattended paid API calls. Existing Rev36 and v0.8.62 unchanged until authorized release.
