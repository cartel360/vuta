# vuta.

**Your media. Your pace.** Vuta sasa, enjoy baadaye.

Vuta prepares authorized media on a server and lets you save it to your device. A private browser session owns each queue. No account is required. Server jobs can continue after the app closes. Device saves may pause.

[Desktop preview](docs/screenshots/home-1366.png) · [Mobile preview](docs/screenshots/home-390.png)

## Start with Docker

Use a recent Docker Compose with support for !override and !reset. From this folder run

```sh
cp -n .env.example .env
# Edit .env to enable an authorized source.
docker compose up --build
```

Visit http://localhost:5173 using that exact hostname. To enable a direct file host set `DIRECT_HOSTS=media.example.org` with your own public HTTPS hostname. Use a comma-separated list without spaces, schemes, ports or paths. Leave `PLATFORMS` empty unless the service and rights holder permit the particular use. Accepted identifiers are `YouTube,TikTok,X`. Restart the services after changes. **All sources start disabled.** The interface displays what your operator enabled.

1. Paste a public media link and choose **Get Media**. Choose only media you are allowed to download.
2. Pick an available format, then choose **Download**. Watch server preparation in Downloads.
3. Once the file is **Ready to save**, choose **Save to device**. With supported browser storage Vuta keeps a local copy and starts a browser export. You can export it again later.
4. Use History to find prepared, expired, cancelled or failed jobs. Clearing history also deletes corresponding server files and local copies. Export anything important first.

## Run without containers

Use Linux or macOS with Python 3.14, Node 24, npm, Redis, FFmpeg and ffprobe on PATH. The pinned environment uses Python 3.14 syntax. Use a dedicated Redis instance. Run these commands from the repository root.

```sh
python3.14 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.txt
(cd frontend && npm ci)
cp -n .env.example .env
# Edit .env. The backend loads it automatically and honors process overrides.
make migrate
```

With the dependencies installed, run `./scripts/dev.sh` from the root for a local stack. This starts dedicated loopback Redis on 16379 unless REDIS_URL is already set. Stop it with Ctrl+C. The helper parses .env with python-dotenv.

For manual startup instead, start Redis on loopback port 6379. Run each of these in a separate terminal from the root, with the same environment for all backend processes.

```sh
(cd backend && .venv/bin/uvicorn app.api.main:app --no-access-log)
(cd backend && .venv/bin/celery -A app.core.config:queue worker --pool=prefork --concurrency=3)
(cd backend && .venv/bin/celery -A app.core.config:queue beat)
(cd frontend && npm run dev)
```

On macOS use containers for worker isolation and to avoid platform-specific fork restrictions. Never use threaded or greenlet Celery pools with the local DNS guard. The default local database is backend/vuta.db. Alembic tracks the schema. Back up the DB before running `make migrate` on an existing instance.

## Configuration

| Variable | Purpose and default |
| --- | --- |
| ORIGIN | Exact browser origin including scheme and port, no trailing slash. HTTPS enables Secure cookies. |
| DIRECT_HOSTS / PLATFORMS | Opt-in source lists described above |
| MAX_BYTES / MAX_SECONDS | 0 removes the per-file cap. Set a positive byte count to opt into a cap. Duration defaults to 7200 seconds. |
| MAX_STORAGE | 20000000000 byte admission threshold. Also enforce a filesystem quota. |
| WORKERS / RATE_BYTES | Three worker slots in Compose. Bytes per second per retrieval, zero for unlimited. |
| PARALLEL_RANGES | Set 0 for sequential retrieval. Eligible downloads still checkpoint each chunk. |
| CHUNK_CONNECTIONS | Maximum concurrent chunk requests per transfer (1–6, default 3). A configured rate limit forces sequential reads. |
| TASK_TIMEOUT | 21600 seconds per worker task. |
| GLOBAL_RATE_BYTES | Combined inbound bytes per second at the Compose gateway. Zero for unlimited. |
| READY_HOURS / PAUSED_HOURS / FAILED_HOURS | 24 / 24 / 12 hours |
| HISTORY_DAYS | 30 days after expiry or cancellation |
| DATABASE_URL | SQLite by default. PostgreSQL uses postgresql+psycopg. |
| REDIS_URL / STORAGE | Local broker URL and storage path. Compose assigns private service addresses and a named volume. |
| POSTGRES_PASSWORD | Strong URL-safe production password. Never commit .env. |
| EGRESS_PROXY | Internal CONNECT gateway assigned by Compose. Only configure a trusted gateway that validates each destination. |

## Verify

```sh
# Dedicated test Redis in a separate terminal
redis-server --bind 127.0.0.1 --port 16389 --save "" --appendonly no
# From repository root
make lint test build
cd frontend
npx playwright install chromium
npm run integration
npm run e2e
```

Backend tests use disposable SQLite, generated media, mocked upstream responses and Redis DB 14. Use TEST_REDIS to select a separate test broker. Playwright runs the compiled app on 5197. The integration suite launches a loopback API on 8197 and a Celery test worker using generated video. It checks the exported checksum after pausing and reloading. The e2e command creates desktop and mobile screenshots in frontend/test-results. Set CHROME_CHANNEL=chrome for an installed Chrome. To check the installable app use a production build over HTTPS or localhost. Run `npm run icons` in frontend with Playwright Chromium installed to regenerate launcher icons.

## Implementation and deployment

React, strict TypeScript, Vite, Tailwind, a local shadcn-style Button using Radix Slot and CVA, Lucide, Zustand, React Router, TanStack Query, Dexie and Workbox power the client. FastAPI, Pydantic, SQLAlchemy, Alembic, Celery, Redis, yt-dlp and FFmpeg handle server work. SQLite suits local development. The production overlay uses PostgreSQL and Nginx.

- [Architecture and adding providers](docs/architecture.md)
- [API and session handling](docs/api.md)
- [Pause, resume and recovery](docs/download-lifecycle.md)
- [Deployment and migrations](docs/deployment.md)
- [Threat model and operational controls](docs/security.md)
- [Browser capabilities](docs/browser-compatibility.md)
- [Outstanding work](docs/roadmap.md) and [verification record](PROGRESS.md)

Vuta supports progressive HTTPS files and compatible separate YouTube video and audio tracks. The Video tab pairs MP4 with M4A and WebM with WebM audio, then FFmpeg muxes them without re-encoding. The displayed combined size excludes final container overhead. Platform extraction availability varies. DRM, login, playlists and live media are outside this implementation. Efficient resume uses validated ranges. When no reliable validator is available, Resume re-reads and verifies the saved prefix before appending. Retry from start discards partial data. Offline metadata and browser files may be evicted. This is a single-host MVP. Review the security and deployment notes before exposing it publicly.

## License

Vuta is open source under the [ISC License](LICENSE). You can use, modify, and distribute Vuta, including commercially, as long as you keep the copyright and permission notices in all copies.

The license covers Vuta’s code. You still need permission to download and use media from third-party sources.
