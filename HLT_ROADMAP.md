# HLT independent integration roadmap
Revision 1 | 2026-11-29 JST | candidate branch only
Hub's existing H01-H12 stays 9/12 implemented/CI, 2/12 limited PC evidence; HLT metrics separate. Trading Lab formal v0.8.49 (586 CI; 58.6% estimate excludes D6). Hub integrated Rev.22 pinned f72d0f03, publication 81254236; old recovered channel unchanged. HLT start after successful H06/H10 CI (real acceptance remains open).
Canonical coordination: Hub Issue10 and Trading Lab PR68. Contract: HLT_LOCAL_CONTRACT.md. Joint fixture: fixtures/hlt_local_v1.json. HLT01 design awaits Lab acknowledgement/independent test; no new runtime permission.

| Gate | estimate | formal status | implementation/evidence | remaining / next | routine user requests |
|---|---:|---|---|---|---:|
| HLT-00 |100%|PASS-DESIGN|both exact heads, mandatory docs + Issue comments read, existing Hub runtime/providers/GUI and Lab tick + authority/lock inspected; transport selected|refresh heads each handoff|0|
| HLT-01 |80%|CANDIDATE|versioned transport/authority/receipt contract + synthetic vectors; no CI or peer acceptance yet|Lab review, shared vectors and compatibility confirmation|0|
| HLT-02 |0%|OPEN|existing Runtime/Budget/Scheduler/Store/Ledger reuse identified|Hub client/registration/mock, finite controller, tests|0|
| HLT-03 |0%|OPEN|Lab v0.8.49 kernel exists; no live Hub endpoint|Lab host adapter signed release, pairing, explicit scoped permission and 1 artificial job then bounded sequence|0|
| HLT-04 |0%|OPEN|Lab mock two-cycle evidence only, shared compute once|actual AI decisions, 2 cycles, measured receipts and use ledger, no routine operations|0|
| HLT-05 |0%|OPEN|existing checkpoint/revoke/updater identified|transport journal, restart/uncertain/expiry/stop/lock tests|0|
| HLT-06 |0%|OPEN|existing research progress GUI available|minimal status/budget/result/reason/stop, actual Windows acceptance|0|
| HLT-07 |0%|OPEN|transport payload separated in candidate design|second artificial endpoint fixture only; no GL/CBDK work|0|

Equal-weight illustrative estimate 22.5% (100+80 over 8); formal HLT pass 1/8 design-only, live acceptance 0/8. No runtime implementation or mock execution claimed. No extra owner approval or routine operation requested in this turn. No PR47 COMMAND/PLAN, no grant, no scientific run, no 2026 or schedule. No changes to Lab code, main, older update channel or Hub integrated release allowlist. Future HLT code delivery must explicitly account for updater allowlist; no silent widening or manual user installation as routine operation.

Next: review shared contract in both teams, implement Hub-side pure authenticated envelope + local transport adapter and offline mock, then existing runtime wiring; Lab independently handles trusted host binding and existing signed packaging. Continue independent work in parallel. Any contract revision logged with reason/compatibility in Issue10 and PR68; never claim counterpart acceptance without evidence. Stop if live authority unavailable; continue offline implementation.

## HLT-02 transport increment (candidate, CI pending)
Trading Lab Draft PR79 head 1db1db91006ac8e69d2694d96db57e6bc166d1a6 adds transport-neutral controller_tick with saved-session and authority checks. No counterpart acceptance of HLT wire contract yet. Hub app/hlt_local.py provides strict canonical HMAC envelopes, fixed direct HTTP client, response/context digest binding, single in-flight call and mandatory intent/receipt callbacks. dev_hlt_local_test uses artificial mock, including actual loopback HTTP, denial, corruption, duplicate intent and lost reply receipt reconciliation. No production registration/DPAPI grant binding, durable journal, runtime/AI wiring, Lab host endpoint, or release packaging yet. CI pending. HLT-02 estimate 25%, formal OPEN. Overall (100+80+25)/8=25.625% ~25.6%. Design pass 1/8; live acceptance 0/8. No user operation/approval requested. Next: CI, joint receipt/stop schema confirmation, durable existing Store integration and finite controller.

Lab Issue10 comment 7252882491 agrees with basic design and provides independent wire codec at PR79 head95012a23; Lab initial adapter CI46240452109 success. Hub accepts journal size separation, read-only status/receipt, stop reason normalization, cancellation outside lock. Added fixed public HMAC golden request/response vectors for independent interoperability. HLT01 estimate 90%, still candidate pending exact agreement/tests, HLT02 25% pending CI, combined (100+90+25)/8=26.875% ~26.9%. No live action.
