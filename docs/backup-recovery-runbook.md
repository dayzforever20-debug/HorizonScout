# Backup and recovery release runbook

Status: planning only; no production exports or restores have been performed.
Scope: database, application source, infrastructure configuration and separately protected recovery credentials.

## Required controls
- Owner approves a backup provider and budget. Use business-owned storage with encryption at rest and in transit, MFA, versioning/immutability where available, restricted access and a separate backup identity. GitHub is for source only, never customer database exports.
- Automated daily encrypted database backup; target initial recovery point objective <=24 hours, recovery time objective <=4 hours, subject to measured restore tests. Retain at least 7 days, set a documented maximum and legal-hold procedure. Provider point-in-time restore is complementary, not a replacement for independent backups.
- Keep a second encrypted copy offline on an owner-controlled external drive. Store decryption/recovery material separately. Never put credentials, password hashes, raw database dumps or location data into shared folders, chat or unencrypted media.
- Record date, backup ID, status, encryption and integrity verification, retention expiry and restore-test result. Do not log backup contents, connection strings or keys. Alert the owner if a backup fails, misses its schedule or cannot be verified.

## Restore test (synthetic staging first)
1. Use a synthetic-only database with known account, vehicle and feedback fixtures. Confirm its environment marker and approved hostname before any operation.
2. Create encrypted backup through the approved provider. Verify integrity and decryptability through restricted access.
3. Restore to a NEW isolated recovery database, never over staging or production. Keep public application connections disabled; do not reuse credentials. Confirm schema version and expected fixture counts, session security, and application readiness in isolation.
4. Verify account deletions and retention: restoration must not silently reinstate erased accounts or expired data; apply the approved deletion reconciliation workflow before any restored service goes live.
5. Measure recovery time, document evidence, and securely expire temporary recovery resources through an authorized operator.
6. Repeat at least quarterly and following material schema changes. Test the alert delivery separately.

## Current blockers
- Existing Neon production point-in-time history was reported as six hours; daily snapshot scheduling was rejected for the current project. Verify available plans and backup storage costs before enrolling in a paid service.
- Staging Render service creation has not succeeded. Configure staging credentials privately in Render; do not transfer database credentials through chat. Use only a separate staging database and unique staging secrets.
- The application's current initialization needs schema privileges. Split migration credentials from runtime privileges and test restricted runtime roles before production.
- Deletion reconciliation, managed authentication, billing-provider recovery, encryption key recovery, and verified backup/restore evidence remain launch gates.

No real customer data is needed to test this runbook. No production backup or restore is implied by this document.
