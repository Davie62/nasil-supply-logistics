# NASIL production readiness - 26 December 2026

**Release decision - Hold.** Local regression testing is available. There is no verified hosted staging or production deployment. No live data was modified and no external notifications or payments were enabled.

## Changes

- Based on development at 14c1809. The release candidate excludes unrelated local edits.
- Restored the legacy AuditLog model independently of workflow AuditRecord and aligned the image validators with existing migrations. No table drop or rewrite is required. Retain the compatibility and merge migrations in the release.
- Restored private S3 storage with signed media URLs, protected production settings and backup configuration. Added a nonce to JSON-LD. Fixed browser overflow, link visibility and tracking text contrast. Limited delivery image decoding to JPEG and PNG.
- Updated Django to 6.1.4 and pypdf to 7.4.2. Added a synthetic local preview, Playwright journeys, optional axe checks and a staging Compose configuration.
- CI now includes PostgreSQL 17 with Redis 7, SQLite, coverage, browser checks, a restore drill, dependency scanning and production settings checks. Check GitHub Actions for the result on this revision.

## Isolated commit verification

The selected changes passed 336 PostgreSQL tests with 87% coverage. SQLite passed 332 tests with four PostgreSQL-only skips. Both runs used reduced PBKDF2 iterations in the test process only. Chromium journeys and axe checks passed, as did Django checks, migration consistency, Ruff and the repository scanner. This checkout omits the separate Vercel configuration and its two tests.

## Evidence from the original repair workspace

| Check | Result |
| --- | --- |
| Baseline after recovery | PostgreSQL 337 passed, SQLite 333 passed and four PostgreSQL-only skips. 85% measured SQLite coverage. Normal password hashing. |
| Final dependency regression | PostgreSQL 17 passed 338/338. SQLite passed 334 with four expected skips. These runs used Django 6.1.4, pypdf 7.4.2 and reduced PBKDF2 iterations in the test process only. The added test verifies isolation of legacy audit events. |
| PostgreSQL concurrency | All four passed, covering employee IDs, shipment conversion, stale edits and stock issuance. |
| Schema | Django checks and migration dry run passed. The SQLite upgrade rehearsal used a snapshot of the current database, which already had every migration applied. Fresh PostgreSQL and SQLite migrations ran in test databases. |
| Backup | SQLite encrypted backup restored to a separate file. Integrity check passed and all 27 original audit rows matched. Snapshot code includes committed WAL changes. PostgreSQL backup tools were tested with mocks locally. The actual PostgreSQL restore drill remains pending in CI. |
| Browser journeys | Chromium, Firefox and WebKit each passed 14 routes at seven viewport widths from 320 to 1920px. Checked mobile navigation, contact and quotation submissions, login redirect, synthetic staff login and health endpoints. Third-party resource requests were blocked. MFA is covered in backend tests and enabled in the interactive preview. |
| Accessibility | Chromium axe-core 4.14.1 recheck passed after fixes on About, Contact and Tracking. Homepage Lighthouse accessibility scored 100. Automated checks do not establish complete accessibility compliance. |
| Performance | Four concurrent local clients sent 60 public page requests per run. No errors. Last p95 was about 1.98 s while tests ran concurrently. The development server cannot establish hosting capacity. Lighthouse returned NO_NAVSTART on two Chromium versions. The performance target of 85 remains unverified. |
| Configuration | Production check passed with synthetic settings including HSTS, subdomains and preload. No real hostname policy was changed. Static collection dry run found 307 files. Ruff, pip check and the repository scanner passed. |

## Release blockers

1. The Windows-resolved production audit fell from 13 advisories to one. [Pillow CVE-2026-137940](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) has no fix listed by the auditor. No direct ImageMath use was found in application code. Keep the audit visible, review exposure, and retest when a fixed release is available. Verify the Linux runtime separately.
2. The previous preview returned HTTP 410. The original hosting project was unavailable. The new Compose YAML parsed locally, but Docker was unavailable. Test actual HTTPS, proxy trust, PostgreSQL certificate verification, Redis, real private storage, monitoring, and worker scheduling before launch. Preserve HSTS opt-in until domain coverage is verified.
3. Run the PostgreSQL backup and restore drill, compare business records and media, and verify recovery procedures. Require a clean CI run from a complete checkout.
4. Registration depends on verification email. Delivery stays disabled on staging by default. Validate a sandbox mail path, payment integrations and notification retries before enabling those features. Run role-specific browser journeys and sustained staging load tests. Commercial workflows currently have backend regression coverage.
5. Keep security exercises separate from deployment. Establish authorization, data isolation, monitoring, stop conditions and rollback before any exercise. No active attack simulation was performed.

See [the staging guide](DEPLOYMENT.md#isolated-testing-and-staging) for the disposable local preview, verification commands, infrastructure prerequisites and rollback steps.
