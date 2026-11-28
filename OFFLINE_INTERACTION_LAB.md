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
