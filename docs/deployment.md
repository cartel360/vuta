# Single-host deployment

Use current Docker Compose and a filesystem supporting shared POSIX flock. The application uses one SQL database and a shared private media volume. Run one Beat scheduler. Independent hosts with separate lock files are unsafe.

## Development

Run docker compose up --build from the root with .env configured as in README. The frontend binds to localhost on port 5173. Rebuild after source changes. For PostgreSQL in development, set POSTGRES_PASSWORD and DATABASE_URL=postgresql+psycopg://vuta:PASSWORD@postgres/vuta using the matching URL-safe value. Start with docker compose --profile postgres up --build. Changing database URLs does not transfer existing queues.

## Production overlay

1. Allocate a quota-controlled persistent disk and private backups. Use a separate Compose project from development.
2. Set POSTGRES_PASSWORD to a unique URL-safe value and ORIGIN to the exact HTTPS origin. Configure permitted sources and retention. The production overlay selects PostgreSQL.
3. Run the following from the repository root.

```sh
export COMPOSE_PROJECT_NAME=vuta_production
docker compose -f docker-compose.yml -f docker-compose.prod.yml config -q
make prod
docker compose -f docker-compose.yml -f docker-compose.prod.yml ps
curl -fsS http://127.0.0.1:8080/api/v1/ready
```

4. Terminate TLS at a trusted reverse proxy serving that hostname and forward to loopback port 8080. Forward WebSocket upgrades and Range headers. Disable caching, request logging of sensitive URLs and response buffering for media. Enforce per-client limits there. Nginx inside Compose serves the built PWA and streams authenticated responses from FastAPI. Starlette performs range handling while holding a shared file lock.
5. Check /api/v1/health and /api/v1/ready. Confirm Celery receives tasks, Beat publishes maintain and an authorized small sample can be saved. Readiness covers database, Redis and space. Monitor workers separately.
6. Test recovery by stopping a worker during an authorized sample transfer, starting it again and checking that Beat reconciles the row. Allow at least two 30-second intervals. Compare the exported bytes with the source.

The backend runs alembic upgrade head before serving. For a schema change create a new reviewed migration under backend/migrations/versions and test it on a restored database first. Stop scheduling and drain active work before incompatible migrations. Restore the corresponding image, database and media snapshot together for rollback. Avoid removing persistent volumes during normal shutdown.
