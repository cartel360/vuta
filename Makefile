.PHONY: dev prod test lint build migrate
dev:
	docker compose up --build
prod:
	docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
migrate:
	cd backend && .venv/bin/alembic upgrade head
test:
	cd backend && .venv/bin/python -m pytest
	cd frontend && npm test
lint:
	cd backend && .venv/bin/ruff check && .venv/bin/ruff format --check
	cd frontend && npm run lint && npx prettier --check src
build:
	cd frontend && npm run build
