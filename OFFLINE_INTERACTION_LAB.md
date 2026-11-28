# Offline interaction fixture — phase 5

Purpose: exercise browser-level focus, keyboard input, editing, button events, disabled controls, CSS viewport coordinates, and a single explicit click against a standalone synthetic HTML page. It is intentionally not a clone of a live service. The test page uses only local counters and contains no submit form or external endpoint. Browser context is offline, all requests are aborted, and page CSP denies external resources and form actions.

Run: install Playwright 1.51.0 and its Chromium browser, then run `python -m unittest -v dev_offline_interaction_test`.

Tests I–P are browser-level checks in headless Chromium, not tests of Chappy Hub's Qt WebEngine integration, Windows native input, OS coordinate mapping, actual website interaction, or general duplicate-click prevention. The single-click test only checks the fixture emits one local event. The viewport test measures CSS coordinates only. Japanese text insertion is not an IME test. No changes to application recognition, sending, recovery, or client updater are included.

## Phase 6: Qt WebEngine

Playwright I–P passed on Windows and Ubuntu 24.04 after pinning the Linux runner. Add separate Qt WebEngine/QTest I–P checks using the same standalone fixture, an off-the-record profile, and a URL interceptor that blocks all non-data/non-about schemes. CI pins PySide6 6.8.3; Qt's rendering widget receives QTest events only within the artificial window. This does not exercise OS-level SendInput, the actual installed Qt version, a real website, IME, or application automation. No client application files changed.

### First Qt CI failure and corrective action

Windows: all eight tests errored during setup because the JavaScript callback returned a string rather than a Python mapping. Use explicit JSON serialization/deserialization for fixture measurements. Linux: xcb platform initialization failed even after the initial dependency installation; extend dependencies and add ldd preflight and plugin diagnostics. Exact missing Linux library not yet confirmed. No assertions removed or application code changed.

## Phase 7: packaged manual offline dialog

The Debug tab opens a separate manual dialog with its own off-the-record Qt WebEngine profile. The page is embedded synthetic HTML, CSP blocks external resources, and a request interceptor denies all schemes other than about/data. Users manually type the fixed sample text and click a local record button, then explicitly capture a report with counters and boolean checks only. A disabled-button zero-event result alone does not prove an attempt was made. No automatic actions, live page access, message submission, or recovery modifications. The CI integration test exercises the actual packaged dialog in an isolated Qt session. Real installed-client validation remains separate.

## Phase 8: installed-client manual validation — 2026-11-28

Version 0.13.6, user-reported Windows PC results from the offline fixture:

| Observation | First run | Second run (copy/paste) |
| --- | ---: | ---: |
| Focus events | 1 | 1 |
| Input events | 14 | 1 |
| Local click events | 1 | 1 |
| Disabled click events | 0 | 0 |
| Current text matches fixed sample | false | true |
| Text at click matches fixed sample | false | true |
| Fixture checks passed | 3/5 | 5/5 |

Both runs report scope manual_offline_fixture and disabled=true. The first run confirms one local click event even though single_local_click is false: that check combines the count and text-match flag. The text mismatch's cause is unknown; no raw text is present in the report. The second run used the instructed fixed sample copy/paste. No evidence of successful direct IME composition is claimed. Zero disabled events alone does not independently verify an attempted click.

CI evidence: Composer Lab run 46109231488 passed both jobs; Qt run 46109231464 passed 9/9 on each OS including the packaged dialog; earlier Playwright run 46108731140 passed both OS jobs. These counts overlap earlier regression tests and are not independent samples. Installed Qt version was not recorded.

**Decision:** close the bounded manual offline operation research. The second installed-client run satisfies its five fixture checks. No more fixture expansion or client update is required for this milestone. The production browser recognition, automatic send/retry paths and actual service interaction remain unchanged and unverified. For manual real-page acceptance, a user may independently type and submit one test message using the ordinary interface and confirm its response; this is not an automated operation or a claim of successful live integration. Do not treat offline results as evidence of live sending capability.

The record contains counters and boolean observations only, no personal message content or URLs.

## Phase 9: one-shot artificial page self-test

Add one explicit start button to the separate offline dialog. A parameterless function embedded in the synthetic page writes its fixed sample `続けてー`, dispatches one synthetic input event and records one local click. It refuses dirty or previously used fixtures, locks until reset, and returns counters/boolean checks. This exercises DOM event handling, not native keyboard input, pointer injection, real website interaction, or unattended message submission. It has no reusable target or live-page adapter. Existing manual test stays unchanged. CI verifies one click, reset, repeat refusal, and preservation of a dirty artificial draft.

### One-shot first CI result

Both OS runs (46110641510) passed 9/10 tests. The new self-test wrote its fixed sample, emitted one input and one local click, but recorded zero focus events. Explicitly focus the isolated Qt view before the fixture call, and require the actual fixture focus event and active element before modifying its sample input. This is a proposed fix, not a verified result. No live browser interaction changes.

### Second one-shot CI result

Run 46111276655: Windows 10/10 passed, Ubuntu 9/10 passed with the new fixture test timing out waiting for a copyable report. The exact reason was not retained by the old UI, so focus timing is a hypothesis, not a proven cause. The next candidate targets the fixture rendering widget and defers its single local invocation by 150 ms using an owned single-shot timer. Known failure reasons are displayed, and CI reports them rather than just timing out. No live browser or send/retry path changes; no automatic retry.
