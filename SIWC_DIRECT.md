# Chappy Hub v0.14: direct Sign in with ChatGPT / Responses

2026-11-28: User selected general-purpose Responses API rather than Codex. Codex candidate is parked, not released; its GUI CI 46116258992 failed and is not evidence of success. Existing v0.13.7 manifest remains unchanged. Do not include parked Codex files or the experimental Codex button in the direct-route release.

Official references:
- https://developers.openai.com/siwc/token-sharing-open-source
- https://developers.openai.com/siwc/token-sharing-open-source/sign-in
- https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference
- https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations

Implemented: pure protocol helpers for one-use OAuth preparation and callback validation, account-specific visible model catalog, text history requests, and terminal stream classification. Eight synthetic unit tests. No network or token capture/persistence. UUID host ID must be persisted before first sign-in. No license is declared in the public repo; owner must choose whether to release it under an open-source license before relying on OSS eligibility. Do not invent a license or use another application's client identity.

Next actual milestone: confirm eligibility; implement system-browser loopback sign-in, verified OIDC signature/issuer/audience/expiry/nonce and granted scope, account-specific secure credential storage, renewal/revocation and explicit user consent. Then a single live catalog lookup and one streamed text request, using the public API only. Do not silently switch to billable API keys or private ChatGPT endpoints. HTTP requests use store=false, stream=true, full necessary local history; no previous_response_id or unsupported fields. No continuation if interrupted, incomplete or failed, including plan limits. No existing ChatGPT history, hosted Python, file search or connectors; local tools would be separate opt-in work. No real authentication or inference verified yet.

## Login candidate and tool integration scope

Protocol CI 46117239970 passed both OSes (8 tests per OS). Official cookbook https://developers.openai.com/cookbook/articles/sign-in-with-chatgpt explicitly includes personal locally run projects; no license change made. Eligibility for general distribution remains separate. Added a user-initiated loopback listener, public endpoint code exchange, RS256 verification against fixed OpenAI JWKS, account subject match, grant/expiry checks and model lookup. No live OAuth or token storage yet; callers must persist host ID before sign-in and safely store issued registration/credentials before deployment. No UI invocation until that work is completed. Tests use fake loopback browser and locally generated signing keys; no actual account credentials. GitHub integration will require separate authorization, app-side function execution and per-repository permissions; existing ChatGPT plugins do not transfer, and hosted MCP is unsupported on this route. Prioritize login/catalog then single text turn before adding tools. Keep v0.13.7 manifest unchanged.
