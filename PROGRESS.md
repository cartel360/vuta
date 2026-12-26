# Vuta implementation plan
1. Establish typed clients, database, migrations, private sessions and navigation.
2. Inspect approved public sources through Celery. Bind selection to server metadata.
3. Persist queue, verify partial content validators, lock jobs and serve ranges.
4. Add offline shell, OPFS checkpoints and recovery.
5. Exercise isolation, interruptions and deployment. Document gaps.

## Decisions and risks
SQL is authoritative. Celery messages are wakeups. Use local advisory file locks across workers and delivery on one shared Linux host, atomic state predicates for controls. DNS changes and redirects require connection-time filtering. Restrict direct hosts by configuration. Never assume platform permission from public visibility. Limit platform support to progressive streams with verifiable HTTP semantics. FFmpeg only transcodes local audio.
Inspection FETCHING_METADATA → success or failure. Server QUEUED → DOWNLOADING → PROCESSING → READY. Active → PAUSING → PAUSED → QUEUED. Failure → FAILED → QUEUED. Cancellation → CANCELLED. Retention → EXPIRED. Device READY → TRANSFERRING → PAUSED or COMPLETED independently. Browser closure can interrupt device saves.

## Implemented
- React/TypeScript responsive UI, settings, previews, queue, history, policy pages and scoped PWA shell.
- SQL schema and migration, expiring sessions, conditional state transitions, private range delivery, WebSocket snapshots and polling.
- Configurable direct and platform providers, Celery inspection and retrieval, revalidation, cooperative interruption, conversion and maintenance.
- Browser-managed OPFS transfers, native fallback, IndexedDB recovery and offline records.
- Infrastructure definitions, private CONNECT gateway, CI checks, generated icons and operator documentation.

## Verification
SQLite migration and schema comparison succeeded. Ruff, ESLint, Prettier, strict TypeScript, production PWA build and npm audit succeeded. 33 Python tests passed, including live Redis/Celery transport, pause, recovery checksums, FFmpeg, range responses and session isolation. Starlette issues an HTTPX TestClient deprecation warning. Three frontend unit tests and four Chrome production-build tests passed, including offline reload. No external platform was contacted by automated tests.

The combined browser integration passed against a loopback FastAPI instance, real Redis broker, Celery test worker and generated MP4 source. The test paused during server retrieval, reloaded, resumed and verified the exported SHA-256 digest.


The isolated local launcher passed readiness checks through Vite and exposed the configured provider list. It used alternate ports to avoid interfering with pre-existing frontend and API processes. Both Compose configurations validated. The development frontend container built and runs as node.

## Outstanding release checks
- Backend container package downloads remained in progress during local verification. No complete Compose or PostgreSQL deployment was exercised.
- Verify authorized live platform examples, gateway egress, production TLS, privacy settings, quotas and install flows on actual mobile devices.
- Server resumption requires a compatible strong validator. OPFS can lose uncommitted bytes during a browser crash. Device exports are browser-managed.
- No distributed lock service, per-job conversion sandbox or production load test. See docs/roadmap.md.

## Local source configuration
Backend processes now load the root .env by default, preserving explicit environment overrides. Source names tolerate whitespace and mixed case. Confirmed the live /api/v1/platforms response through localhost:5173 listed YouTube, TikTok and X. Direct hosts were empty. The home page refreshes disabled source lists every five seconds. Frontend lint, tests and production build passed after this change. Restart the API and workers after source configuration changes.

## YouTube Mix inspection
Confirmed that a shared youtu.be link with a Mix list parameter failed single-video extractor selection. The UI and provider now canonicalize individual video links and reject playlist-only input. The supplied link displayed 10 preview options in local Chrome without starting retrieval. Nine targeted backend checks and four frontend tests passed, along with lint and production build.

## YouTube video options
Added compatible MP4/M4A and WebM video/audio pairs, track-aware recovery and FFmpeg stream copying. The Video and Audio controls keep the original inspection indices. Live Chrome preview reported eight video options across 144p, 240p, 360p and 480p for the supplied link. No media was retrieved from YouTube. Generated fixtures confirmed resumed merges contain both streams. All 43 backend and five frontend unit tests passed, along with lint and production build.

## Large files
MAX_BYTES=0 disables the individual size cap across inspection, retrieval and processing. Aggregate storage and free-space checks remain. Migration 002 widens PostgreSQL counters and retains SQLite's native 64-bit integers. Verified 44 backend tests, five frontend tests, lint, build, migration check and Compose validation. Live Chrome inspection displayed 12 video choices including 2.70 GB 1080p MP4. Multi-gigabyte delivery was not exercised.

## Recovery and throughput
The missing-validator failure now offers Resume on legacy rows. Strong ETags and qualifying Last-Modified dates permit validated range transfers. Without those, the worker compares the entire partial file to a fresh response before appending. The UI shows verification progress separately. Failed processing can reuse complete input tracks. Rate-unlimited, eligible range sources use bounded parallel reads. The OPFS worker writes in place and flushes periodically, with a writable-stream fallback.

Validated 50 backend tests, six frontend unit tests, five browser checks and one integrated browser/worker test. The reported 29,818,880 of 29,873,073 byte boundary was reproduced using synthetic bytes with a matching final checksum. The 24 MiB device writer test also matched its source. The controlled per-connection latency comparison measured 9.57 MiB/s sequentially and 19.13 MiB/s with two reads. This does not predict upstream network performance. The local API and worker were restarted and the readiness check passed. No live media was downloaded for testing.

## Persistent chunk recovery
Implemented database checkpoints, local SHA-256 verification, adaptive concurrency, per-range retries and provider URL refresh for eligible transfers. Existing partial files retain streaming verification. Applied migration 003 locally. All 59 backend tests and six browser tests passed with generated fixtures. Live YouTube throughput remains unmeasured.
