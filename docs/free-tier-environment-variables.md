# QueryLens Free-Tier Environment Variables Reference ($0/month)

> **Security Rule**: Never commit real database passwords, JWT secrets, Fernet keys, or Upstash tokens to Git. Set sensitive variables directly in the Render Dashboard (`sync: false` in `infrastructure/deploy/render.free.yaml`).

---

## 1. Backend Web Service (`querylens-api` — Render Free)

| Variable | Required | Example Format (Placeholder) | Purpose & Security Notes |
|---|---|---|---|
| `APP_ENV` | Yes | `production` | Enables fail-fast production startup checks (`validate_production_settings`) |
| `EXPOSE_API_DOCS` | Yes | `false` | Disables `/docs`, `/redoc`, and `/openapi.json` publicly in production |
| `RUN_MIGRATIONS` | Recommended | `true` | Runs idempotent `alembic upgrade head` in `entrypoint-backend.sh` (replaces `preDeployCommand`, unsupported on Render Free) |
| `UVICORN_WORKERS` | Yes | `1` | Keeps memory footprint comfortably under Render Free's `512 MB` cap |
| `QUERY_EXECUTION_MODE` | Yes | `free_demo` | Runs bounded inline PostgreSQL `EXPLAIN` instead of dispatching to Celery |
| `CELERY_ENABLED` | Yes | `false` | Disables Celery broker connections & pings (`/health/worker` reports `disabled`) |
| `FREE_DEMO_MAX_CONCURRENT_JOBS` | No (`2`) | `2` | Caps concurrent inline `EXPLAIN` threads via bounded `ThreadPoolExecutor` + `asyncio.Semaphore` |
| `FREE_DEMO_JOB_TIMEOUT_SECONDS` | No (`15`) | `15` | Hard timeout canceling active `psycopg` query & preventing late completion overwrite |
| `APP_DATABASE_URL` | Yes | `postgresql://querylens:<OWNER_PW>@ep-app.aws.neon.tech/querylens_app?sslmode=require` | Owner connection used for boot/CLI Alembic migrations |
| `APP_RUNTIME_DATABASE_URL` | Yes | `postgresql://querylens_runtime:<RT_PW>@ep-app.aws.neon.tech/querylens_app?sslmode=require` | Non-superuser `NOSUPERUSER` role enforced by API runtime for PostgreSQL RLS |
| `DEMO_DATABASE_URL` | Yes | `postgresql://querylens_readonly:<RO_PW>@ep-demo.aws.neon.tech/querylens_demo?sslmode=require` | Read-only connection parsed automatically into starter workspace `DBConnection` |
| `DB_POOL_SIZE` | No (`3`) | `3` | Conservative pool size suited for Neon Free + `512 MB` RAM (`connect_timeout=10s` built-in) |
| `DB_MAX_OVERFLOW` | No (`5`) | `5` | Bounded burst SQLAlchemy connections |
| `DB_POOL_RECYCLE` | No (`300`) | `300` | Recycles idle sockets before Neon's 5-minute compute suspend timeout |
| `REDIS_ENABLED` | Yes | `false` (default) or `true` (Upstash) | Defaults `false` so blueprint boots clean without Redis; flip to `true` when providing `REDIS_URL` |
| `REDIS_URL` | If `REDIS_ENABLED=true` | `rediss://default:<UPSTASH_TOKEN>@<HOST>.upstash.io:6379` | TLS connection string for Redis rate limiter + L2 cache (not Celery) |
| `RATE_LIMIT_ENABLED` | Yes | `true` | Keeps auth & API rate limiting active |
| `RATE_LIMIT_IN_MEMORY_FALLBACK` | No (`true`) | `true` | Bounded LRU (5,000-key) in-memory sliding windows used when Redis is disabled or errors cleanly |
| `TRUSTED_PROXY_IPS` | Recommended | `10.0.0.0/8,172.16.0.0/12` | CIDR proxy subnets permitted to unwrap `X-Forwarded-For` right-to-left |
| `CREDENTIAL_ENCRYPTION_KEY` | Yes | `<FERNET_KEY>` | Encrypts stored DB passwords; generate locally via `Fernet.generate_key()` |
| `JWT_SECRET_KEY` | Yes | `<AUTO_OR_48_BYTE_RANDOM>` | Signing key (`>= 32` bytes) for HS256 access tokens (`generateValue: true` supported) |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | No (`15`) | `15` | Short-lived access JWT TTL stored strictly in client React memory |
| `REFRESH_TOKEN_EXPIRE_DAYS` | No (`7`) | `7` | Rotating opaque refresh cookie lifetime backed by hashed `refresh_tokens` |
| `COOKIE_SECURE` | Yes | `true` | Required by `validate_production_settings` & `SameSite=None` |
| `COOKIE_SAMESITE` | Yes | `none` | Required between distinct `*.onrender.com` origins; protected by Origin/Referer CSRF check |
| `CORS_ORIGINS` | Yes | `https://querylens-web.onrender.com` | Exact HTTPS Static Site origin (no `*`, no `http://localhost`) |
| `ALLOWED_TARGET_HOSTS` | Yes | `ep-demo.aws.neon.tech` | Explicit hostname SSRF allowlist matching `DEMO_DATABASE_URL` host |
| `METRICS_BEARER_TOKEN` | Yes | `<RANDOM_TOKEN>` | Protects `/metrics` & `/api/v1/health/metrics` with constant-time comparison |
| `QUERY_STATEMENT_TIMEOUT_MS` | No (`5000`) | `5000` | Transaction-local Postgres timeout for target `EXPLAIN` queries |
| `QUERY_LOCK_TIMEOUT_MS` | No (`1000`) | `1000` | Prevents lock queuing on target relations |

---

## 2. Frontend Static Site (`querylens-web` — Render Static Site)

| Variable | Required | Example Format (Placeholder) | Purpose |
|---|---|---|---|
| `VITE_API_BASE_URL` | Yes | `https://querylens-api.onrender.com/api/v1` | Build-time Vite URL targeting your deployed Render Free Web Service |
| `VITE_ERROR_TRACKING_ENDPOINT` | Optional | *(leave blank)* | Optional client crash webhook endpoint |

---

## 3. Generating Local Cryptographic Keys

Run locally before pasting values into Render Dashboard:

```bash
# Fernet Key (for CREDENTIAL_ENCRYPTION_KEY)
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

# High-Entropy Secrets (for JWT_SECRET_KEY / METRICS_BEARER_TOKEN / DB roles)
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```
