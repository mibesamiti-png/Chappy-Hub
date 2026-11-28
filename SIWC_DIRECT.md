# Chappy Hub v0.14: direct Sign in with ChatGPT / Responses

2026-11-28: User selected general-purpose Responses API rather than Codex. Codex candidate is parked, not released; its GUI CI 46116258992 failed and is not evidence of success. Existing v0.13.7 manifest remains unchanged. Do not include parked Codex files or the experimental Codex button in the direct-route release.

Official references:
- https://developers.openai.com/siwc/token-sharing-open-source
- https://developers.openai.com/siwc/token-sharing-open-source/sign-in
- https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference
- https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations

Implemented: pure protocol helpers for one-use OAuth preparation and callback validation, account-specific visible model catalog, text history requests, and terminal stream classification. Eight synthetic unit tests. No network or token capture/persistence. UUID host ID must be persisted before first sign-in. No license is declared in the public repo; owner must choose whether to release it under an open-source license before relying on OSS eligibility. Do not invent a license or use another application's client identity.

Next actual milestone: confirm eligibility; implement system-browser loopback sign-in, verified OIDC signature/issuer/audience/expiry/nonce and granted scope, account-specific secure credential storage, renewal/revocation and explicit user consent. Then a single live catalog lookup and one streamed text request, using the public API only. Do not silently switch to billable API keys or private ChatGPT endpoints. HTTP requests use store=false, stream=true, full necessary local history; no previous_response_id or unsupported fields. No continuation if interrupted, incomplete or failed, including plan limits. No existing ChatGPT history, hosted Python, file search or connectors; local tools would be separate opt-in work. No real authentication or inference verified yet.
