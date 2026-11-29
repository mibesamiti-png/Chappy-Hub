# HLT desktop integration acceptance / 2026-11-29 JST

Scope: Hub commands; Lab executes the existing fixed artificial kernel. No live grant, real AI request, PR47 COMMAND/PLAN, market/holdout access or scheduled task.

## Changes and reuse
- Lab DataDesktop uses existing LocalCycleHost, ListenerLifecycle, common execution lock, finite session, authenticated dispatcher and immutable journal. Busy/update exclusion is held until listener and request workers drain. Startup restores exact records; a normal close preserves grant/checkpoints; owner stop persists revocation.
- Installed vault.py was read from the existing application and matches the published SHA256 3a653fbc656016e1a2236107f62d08fbda57631c21dd5185ca86e338e56e2ad2. Its Vault.save/load validates GitHub tokens and cannot store pairing JSON. PairingVault reuses the unchanged dpapi/atomic primitives, with strict HLT record validation and no plaintext fallback.
- Initial Lab approval creates one 30-minute / 2-cycle / 40-tick synthetic session, separate from all previous PR47 budgets. Initial Hub setup selects the encrypted hlt_pairing.dpapi, verifies signed metadata and separately requests exact GPT/DeepSeek egress/model/budget consent. No displayed/copied key or recurring file transfer.
- Hub uses existing project binding, identity fingerprints, Store, Scheduler, Runtime, provider adapters and usage Ledger. Read-only connection probes can wait for the peer; ambiguous mutation/AI claims never replay. Saved models and consumed counters are reused on restart.
- Signed stop observations UNKNOWN / STOP_PENDING / STOPPED are distinct from local revocation. Only a verified STOPPED response is shown as peer confirmation.
- Both reviewed module sets are embedded into existing updater targets. Hub retains the deployed Rev.22 exact 21-file update contract; changing its manifest allowlist would reject existing clients. Lab retains its signed six-file update and original four supporting source hashes. No old channel changes.

## Measured local checks
- Lab runner ZIP suite: 301 tests, 0 failures/errors, 1 pre-existing skip. Includes four desktop binding tests for explicit-only setup, exact restoration, preserved normal-close consent, persistent owner cancellation, partial-setup refusal and embedded imports.
- Hub HLT unit/desktop checks: 24 tests, 0 failures/errors; DPAPI check is skipped/OPEN in the restricted execution token. Cross-repository existing acceptance: two synthetic cycles, 18 ticks, 8 fixture decisions, one calculation; no actual provider request.
- Hub old-updater test applies embedded HLT to a temporary Rev.22 installation, verifies no missing module dependency, idempotent repeat and interruption rollback while preserving a user-setting sentinel.
- Bundled-source equality, release manifest hashes and Python compilation pass.
- Initial wider ad-hoc Hub test run also exposed an inherited legacy foundation-channel manifest assertion (excluded by the repository's official integrated local_validation.py) and local Tk initialization failures. The legacy channel was not modified. Official integrated CI remains the release gate.
- Windows may abort an oversize HTTP socket with unread bytes instead of delivering the rejection body. The existing test now accepts only Windows abort/reset 10053/10054, still requiring zero kernel calls and unchanged cursor.

## Explicitly unverified
- Current restricted execution token cannot perform the installed DPAPI primitive (DPAPI_FAILED). No fallback or security bypass; actual protected handoff remains an acceptance gate.
- New Tk startup/layout cannot initialize Tcl in this Work token. Windows/Linux CI adds the full packaged DataDesktop startup and existing GUI checks.
- Current installed Lab window title is v0.8.49. New candidate installation/update, real saved permission restoration, real model judgments and two installed-app cycles remain unverified.
- D3 / CTL-001 remains BLOCKED / UNVERIFIED: original private registry, exact common research DB, private results/checkpoints, original research version and independent-session continuity have not been established. No substitute DB, reacquisition or scientific rerun.

## Three roadmaps
| Track | Formal state | Candidate change | Remaining |
|---|---|---|---|
| Hub H01-H12 | 9/12 implemented/CI (75%), limited PC evidence 2/12 | H04/H07/H08/H09/H10 desktop linkage and compatible delivery | Exact-head CI, installed acceptance; no new formal gate closed |
| HLT-00..07 | 2/8 design acceptance, installed acceptance 0/8 | HLT02/03/05/06 wired into existing applications; HLT04 existing fixture retained | Actual setup/DPAPI/AI/installed lifecycle; HLT07 minimal generic check still open |
| Lab D0-D7 | D0 closed; D1/D2/D3/D4/D5/D7 partial; D6 locked | D2/D5 local host integration, D7 existing-row control; v0.8.50 candidate | CI/delivery, installed finite-scope acceptance; D3 remains separate |

UX-01: routine owner requests 0; actual new setup/grant/egress actions 0 in this Work. The new setup UI still requires explicit owner consent; development instructions do not supply it.

## Next gate
Publish candidate source, inspect exact-head Windows/Linux CI, then integrate only verified payloads into the current Hub integrated channel and Lab signed source channel. Verify commit signatures/tree/manifest before claiming formal delivery. Preserve this report with final SHAs, CI and actual acceptance status; no CI-only installed-success claims.
