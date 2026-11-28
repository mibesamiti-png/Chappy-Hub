# Chappy Hub v0.14 — official Codex integration

Decision 2026-11-28: separate official integration from legacy WebView. No modifications to existing web input or send/retry paths.

References:
- https://developers.openai.com/codex/app-server
- https://developers.openai.com/siwc/token-sharing-open-source
- https://developers.openai.com/siwc/token-sharing-open-source/codex-app-server
- https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations

Stage 1: explicitly invoked local app-server startup probe, stdio JSONL, initialize/initialized, account/read and model/list only. No inference, token access, browser cookies, login implementation, or session changes. Account data is reduced to account type and catalog counts. Catalog presence is not model entitlement. Actual native executable must be installed by user through official distribution. CI uses a fake subprocess, not real Codex.

Stage 2: verify native CLI version and account/authentication on user PC; assess official login and SIWC eligibility before implementing OAuth. Repository is public but no license is declared; do not select a license without owner authorization. No assumption that custom SIWC eligibility is established.

Stage 3: after successful authentication, explicitly authorized test thread and one bounded text turn, read-only sandbox and no automatic approvals. Verify completed status before enabling continuation. Later persistent threads and goals with user-selected workspaces, explicit bounds, cancellation and usage-limit stop. No import of ChatGPT Web conversations; no unapproved billing fallback.

Current v0.13.7 remains unchanged. This candidate is not yet a client release.

## Stage 2 candidate — explicit client-side probe UI

The initial fake-server CI passed on both OSes (46115835418). Add a Debug-tab button that opens a separate read-only connection dialog. The user must install the official CLI, use its own documented login, select the native executable (not a shell wrapper), and explicitly start the probe. The dialog launches only the startup probe on a worker thread, with a bounded RPC timeout; it does not implement custom OAuth or inference. Copyable output is restricted to account category, model catalog count, and fixed diagnostic fields; not email, tokens, path or raw server output. The UI uses the existing user's Codex installation/configuration; authentication and actual model entitlement remain unverified. CI adds a fake-server GUI test and missing-path test. Current manifest remains 0.13.7 until CI completes.
