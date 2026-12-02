.PHONY: help up down logs ps migrate db-backup prod-build test test-backend test-analyzer test-frontend lint lint-backend lint-frontend build

help:
	@echo "QueryLens Developer Commands"
	@echo "  make up             Start all services via Docker Compose"
	@echo "  make down           Stop all services"
	@echo "  make migrate        Run Alembic migrations (local venv against localhost:5432)"
	@echo "  make test           Run analyzer, backend, and frontend tests"
	@echo "  make lint           Run ruff, mypy, eslint, and tsc checks"
	@echo "  make build          Build all Docker images"

up:
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f

ps:
	docker compose ps

migrate:
	cd backend && ../.venv/bin/alembic upgrade head

seed-demo:
	docker compose exec -T demo-postgres sh -c 'psql -v ON_ERROR_STOP=1 -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"' < database/seeds/02_seed_benchmark.sql

test-analyzer:
	.venv/bin/pytest analyzer/tests -v

test-backend:
	cd backend && ../.venv/bin/pytest tests -v --cov=app --cov-report=term-missing

test-integration:
	set -a && . ./.env && set +a && DEMO_DB_HOST=localhost DEMO_DB_PORT=5433 APP_DB_HOST=localhost APP_DB_PORT=5432 .venv/bin/pytest backend/tests_integration -v

test-frontend:
	cd frontend && npm test -- --run

test-e2e:
	cd frontend && npm run test:e2e

test: test-analyzer test-backend test-frontend

lint-backend:
	.venv/bin/ruff check backend analyzer
	.venv/bin/ruff format --check backend analyzer
	.venv/bin/mypy --config-file backend/pyproject.toml backend/app analyzer

lint-frontend:
	cd frontend && npm run lint && npm run typecheck

lint: lint-backend lint-frontend

build:
	docker compose build

db-backup:
	./infrastructure/scripts/backup-db.sh

prod-build:
	ENV_FILE=.env.production.example docker compose --env-file .env.production.example -f docker-compose.prod.yml build
