# Contributing to QueryLens

## Development Workflow

1. Create a feature branch from `main` (`feat/<scope>`, `fix/<scope>`, `docs/<scope>`).
2. Keep business logic out of FastAPI route handlers (`api/v1/` -> `services/` -> `repositories/`).
3. Never commit secrets, `.env` files, or plaintext credentials.
4. Add unit/integration tests alongside every new feature or optimization rule.
5. Run linters, type checks, and test suites before opening a pull request:
   - Backend & Analyzer: `make test-backend` and `make lint-backend`
   - Frontend: `make test-frontend` and `make lint-frontend`

## Commit Convention

Use clear, scoped commit messages:
- `chore(repo): initialize monorepo structure and docs`
- `feat(db): add SQLAlchemy models and initial Alembic migration`
- `feat(api): add health and readiness endpoints`
- `feat(frontend): scaffold React TypeScript workspace shell`
