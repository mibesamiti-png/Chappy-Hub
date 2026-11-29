# Fixed synthetic real-AI acceptance — 2026-11-29 JST

## Outcome
Not accepted: the installed real-AI run safely stopped after one GPT PLAN; no fixed calculation or completed cycle. The finite session is permanently revoked. No retry was performed, no grant/expiry/budget was reset, and updates preserve cancellation and consumption.

## Approved limits and measured facts
User explicitly approved fixed artificial data only, <=30 minutes, <=2 cycles, <=10 AI judgments, <=30,000 reported tokens, and DeepSeek charges only within this test. Lab initial setup was saved at 18:32:24 JST. GPT returned and the run stopped around 18:36:31; signed stop was confirmed before 18:41. This was within the original finite period; subsequent work is offline diagnosis and software delivery, with zero new provider calls.
| Fact | Observed |
|---|---|
| GPT requests | 1, model gpt-6.2-sol, stage PLAN |
| GPT reported usage | input 281 + output 158 = 439 tokens; usage missing 0 |
| GPT actual billed cost | unavailable; not claimed as zero |
| DeepSeek requests / test charge | 0 / 0 USD |
| Authenticated unique HLT requests | 9 persisted anti-replay entries, including status/tick/receipt/stop; update/GitHub traffic is separate |
| Mutation budget consumed | 2 of 40; not the HTTP total |
| seq1 receipt | NEED_DECISION, completed_cycles=0; SHA256 099a9e631224b754b3ecb970271bf3fdf08feeea8c3267792ef2e5638e09f906 |
| seq2 | durable claim; receipt absent; no replay or fabricated completion |
| Fixed computations / completed cycles | 0 / 0; no fixture claim or result |
| Local/peer cancellation | Hub saved revoked=true; verified signed STOPPED / REVOKED; Lab revocation record present and listener drained |
| Routine owner job/result relay | no per-job start or manual result relay; initial file-selector guidance 1 message |
| UX-01 | full acceptance NOT passed; bounded automatic progression observed until safety stop |

## Root cause and offline evidence
Rev.24's read-only evidence UI showed the saved GPT no_proposal with zero budget/tests but an explanation in stop_condition. Existing Lab plan_validate requires all five proposal text fields empty for no_proposal. Passing the observed answer shape with the saved request record into the unchanged validator reproduced PLAN_NO_PROPOSAL; an empty-field abstention passed. This offline check invoked no kernel, provider, or active grant. The Hub prompt omitted the existing abstention semantics and did not explain that template placeholders are not execution-budget limits. Lab's rejection after mutation claim left seq2 uncertain; this has been preserved.

Hub PR #13 explains the existing contract and rejects malformed no_proposal (also nested revision proposals) locally before a Lab mutation. The fix does not weaken Lab validation, force a proposal, authorize new execution, or demonstrate live-AI success. A valid AI abstention may still stop the next separately approved test.

## Delivery and test evidence
Hub PR #12: saved-evidence view; HLT Windows/Linux CI 46248801532 and foundation CI 46248805553 SUCCESS. Installed Rev.24 automatic update/restart observed, delivered integrated_ui.py SHA256 b4bc3ae5483462027e6ce7f70cb0eeb8305145878bd5ea0197703ed1bf031aa1; cancelled state, consumption and saved decision survived.
Hub PR #13 candidate caaa29454e35a73504ac6f905d26469b37b7cb64. Local HLT: 26 PASS / 1 installed-DPAPI skip; offline original Lab validator rejection reproduced. HLT Windows/Linux CI 46249293797 and foundation CI 46249297156 SUCCESS. Rev.25 merged payload 1c9a9cbaede2fab2ad75431a60155771c51b4927. Delivery checked all 21 Git blob identities against the tested local files before SHA256 manifest publication. Existing updater's exact 21-file allowlist and source/hash pinning retained.
Lab remains signed v0.8.50 at 175fee5d6e79379161147549e573a7634eccbabe; original release CI 46246245452 SUCCESS. No Lab permission or update-channel change.

## Three roadmaps and continuation
- Hub H01-H12: 9/12 implementation/CI (75%), limited PC evidence; no formal gate inflated by this failed acceptance.
- HLT-00..07: design acceptance 2/8; implementation reference 62.5%; full installed acceptance still OPEN.
- Trading Lab: reference 64.3%, required D gates partial; D3/CTL-001 BLOCKED/UNVERIFIED, D6 LOCKED. Original private registry, exact common research DB, original result/checkpoint identity and independent-session continuity remain unverified. Synthetic communication is not proof of research inheritance.

Next: complete the reviewed contract-fix delivery and verify preserved stopped state. Preserve the unresolved seq2 and original revoked grant. A later real-AI acceptance needs a new explicit finite authorization; do not reuse this session. No PR47 COMMAND/PLAN, market research, sealed 2026 access, private data disclosure, reacquisition, research rerun, paid fallback or new schedule.

## Installed Rev.25 final observation
At approximately 18:52 JST, automatic update and app restart completed without an owner update operation. Installed revision marker 25 and delivered integrated_ui.py SHA256 `7dc452286771de1b6f06909d73339b9df56645acd2be1b9d3a05c4a5092929ce` match the published manifest. Reopened GUI shows revoked, mutation count 2/40, AI count 1/10, reported tokens 439/30000, peer STOPPED, research/2026 locked. Lab read-only journal remains 9 unique requests, seq1 saved and seq2 pending; no new request/compute. Rev.25 source payload `1c9a9cbaede2fab2ad75431a60155771c51b4927`; manifest publication `ca46086229a1cf9311e1238df00d8b764866c626`. PR #12 and #13 merged. The real session must not be revived after this update.
