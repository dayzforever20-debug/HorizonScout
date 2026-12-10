# HorizonScout production launch gates — 2026-12-10

**Do not merge/deploy to production yet.** The existing beta remains on main. The staging project is separate and contains no copied production customer data.

| Gate | Status and acceptance criteria |
|---|---|
| 1. Registration/login | Current beta uses salted scrypt, hashed tokens, secure cookies. Staging Neon Auth is provisioned, but app integration and tested identity migration remain required. Never accept an OAuth identity based only on an unverified email or username. Link legacy accounts only after proving control of both identities; preserve vehicle profiles and route usage. |
| 2. Google/Apple | Configure business-owned OAuth credentials and exact staging/production redirect origins; test native Apple and Android callback flows. Shared development credentials are not a production solution. |
| 3. Email verification/reset | Staging Neon Auth requires OTP verification, sends verification emails, revokes sessions on reset. Verify real delivery, expiry, replay protection and session revocation in app. Configure business email sender. |
| 4. Owner dashboard | Draft aggregate account overview requires existing owner session and administrator key. Verify 401/403 for nonowners, no credential disclosure, no raw billing claims. Add audited customer management and moderation before launch. Existing pilot feedback export needs stronger owner/session controls and MFA. |
| 5. Billing | Approved Pro $5.99/month or $49.99/year, 14-day trial, beta free, immediate safety warnings free. Set up App Store Connect and Play Console products, server-side verified receipts and renewal/refund/revocation handling. Use signed provider webhooks and idempotency; never trust client subscription claims. Test sandbox renewals and cancellation. |
| 6. Backups | Neon reports no snapshot schedule; attempt to enable daily snapshots rejected by account. Existing point-in-time history is six hours. Enable supported daily encrypted backup, restricted storage, 7+ day retention, and prove restoration into isolated environment. Never commit customer exports or secrets to GitHub. |
| 7. Admin MFA | Require actual phishing-resistant MFA or TOTP for business infrastructure and privileged app sessions; static admin key is not MFA. Secure recovery codes offline, audit access, rate-limit, verify privileged endpoints deny non-MFA sessions. |
| 8. Account deletion | Inventory all related tables and processor data, including fleet, vehicle profiles, beta feedback, road reports, fuel and place records. Implement authenticated confirmation, server-side ownership, transactional deletion/anonymization, revocation, retention disclosure and backup expiry handling; do not delete live customer records during development. Add web and in-app paths. |
| 9. Environment separation | Separate Neon project created (HorizonScout-Staging); staging Render service and secrets not yet configured. Use synthetic accounts only. Do not share keys, billing environments, cookies or production data. |
| 10. Load/alerts | Draft /ready checks database; /health remains process liveness. tools/staging_smoke.py is a bounded readiness smoke check, not capacity validation. Configure external uptime alerts and test failure delivery; run real staging load tests with fake or sandbox maps provider, validate concurrency, distributed rate limiting, connection pooling, latency and quota behavior. |

## Deployment sequence
1. Create separate Render staging service, select launch branch, configure staging database URL privately and unique secrets. Confirm environment identity before startup. No secrets in GitHub.
2. Implement managed auth integration against staging, preserving legacy ownership. Test all gates with synthetic data. Obtain independent review of auth and billing.
3. Verify backup restoration, operational alerts and rollback. Confirm privacy notice, account deletion and app store policies.
4. Only after gates pass, review PR, merge, deploy and smoke-test production; retain rollback commit and database recovery strategy. Do not switch production to the empty staging database.

This document and draft code are not a certification of production readiness.
