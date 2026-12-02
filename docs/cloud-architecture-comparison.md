# QueryLens Cloud Deployment Architecture & Provider Comparison (Stage 3)

> **Important Notice**: No cloud resources, paid tiers, or remote deployments have been provisioned. Every provider configuration in this repository is prepared for user review and requires explicit user approval before provisioning or running remote deploy workflows.

---

## Architecture Evaluation Criteria

QueryLens has four runtime workloads with distinct operational requirements:
1. **Static SPA Frontend** (`frontend/` React 19 + Vite build).
2. **Long-Running Stateful API + Background Celery Worker** (`backend/` FastAPI async API + Celery worker using `psycopg3`, Redis broker, and target Postgres `EXPLAIN` timeouts — **cannot** run cleanly on stateless serverless HTTP lambdas alone without losing Celery worker execution).
3. **Control-Plane PostgreSQL 16 + RLS** (Alembic migrations, owner vs non-superuser `querylens_runtime` role) + **Controlled Synthetic Demo PostgreSQL 16** (`querylens_demo`, read-only role `querylens_readonly`).
4. **Redis 7** (Sliding-window Lua rate limiter, L2 cache, Celery broker/result backend).

---

## Cost-Conscious Provider Comparison

### 1. Frontend Hosting (Static SPA)

| Option | Free / Entry Cost | HTTPS & CDN | SPA Routing & Headers | CI Integration | Verdict |
|---|---|---|---|---|---|
| **Vercel (Hobby / Free)** | Free (personal/portfolio); paid Pro if team | Automatic Edge TLS + global CDN | Native `vercel.json` rewrites & security headers | Official GitHub integration + preview URLs | **Recommended (PaaS Path)** — fast Vite builds, immutable asset caching, zero config |
| **Cloudflare Pages** | Free (unlimited bandwidth on free plan) | Automatic Cloudflare TLS + Anycast CDN | `_redirects` + `_headers` static rules | Native GitHub integration + Workers option | Strong alternative, especially for high-traffic demos requiring unlimited bandwidth |
| **Nginx Self-Hosted (`docker-compose.prod.yml`)** | Included in VPS cost (`$4–$6/mo`) | Let's Encrypt via Caddy/Certbot | Same-origin `/api/` proxy (`nginx.prod.conf`), `SameSite=Lax` cookies work natively | Single Docker Compose deploy | **Recommended (Single-Origin Self-Hosted Path)** |

### 2. Backend API + Background Celery Worker

Serverless functions (Vercel Functions / AWS Lambda) cannot sustain Celery worker daemons and persistent PostgreSQL/Redis connection pools cleanly without re-architecting the broker loop. Container hosting is therefore required:

| Option | Free / Low-Cost Pricing | Background Worker Support | Secrets & Env | Networking & Sleep Behavior | Verdict |
|---|---|---|---|---|---|
| **Render (`render.yaml` Blueprint)** | Free Web Service (sleeps after idle) + paid Worker (`~$7/mo` Starter) | Native separate `worker` service (`type: worker`) sharing container image + private network | Encrypted Env Groups (`sync: false`) | Private internal networking between API, worker, DB, Redis; `preDeployCommand` for Alembic | **Recommended PaaS** — first-class `render.yaml` Blueprint with dedicated Celery worker + `preDeployCommand` |
| **Railway** | Free trial / Hobby (`$5/mo` usage credit) | Native multi-service project (API + Worker + Postgres + Redis) | Shared variable references across services | Private internal DNS (`*.railway.internal`), instant container builds, no cold sleep on Hobby | Excellent low-cost (`~$5/mo` total) alternative for single-dashboard portfolio demos |
| **Single VPS (`Hetzner` / `DigitalOcean` + `docker-compose.prod.yml`)** | `$4–$6/mo` predictable flat billing | Full multi-container Compose (`backend`, `worker`, `frontend`, `redis`, both Postgres instances) | Host `.env.production` (or cloud secret manager) | Isolated internal `backend_net` bridge; same-origin TLS reverse proxy (Caddy/Nginx) | **Best Overall Cost/Control Ratio** — supports *both* `querylens_app` and `querylens_demo` PostgreSQL databases in one `$5/mo` box |

### 3. Managed PostgreSQL (Control Plane + Controlled Demo Target)

| Option | Free / Entry Tier | Dual-DB (`app` + `demo`) & Custom Role Support | Backups & SSL | Verdict |
|---|---|---|---|---|
| **Neon (Free -> Launch)** | Free tier (`0.5 GB` storage, scale-to-zero, branching) | Supports multiple databases & custom non-superuser roles (`querylens_runtime`, `querylens_readonly`); enforces SSL `sslmode=require` | Point-in-time restore (paid), pg_dump supported | **Recommended Serverless Postgres** for Vercel + Render/Railway setups |
| **Render PostgreSQL** | Free 30-day expiring instance; `$7/mo` Basic | Supports custom roles + internal private URL next to Render API/Worker | Automated daily backups on paid tiers | Cleanest co-located option when deploying on Render |
| **Containerized Postgres 16 (`docker-compose.prod.yml`)** | Included in VPS cost (`$4–$6/mo`) | Pre-wired `init-app-db.sh` & `init-demo-db.sh` creating exact `querylens_runtime` & `querylens_readonly` roles | Automated `backup-db.sh` + local/object-store retention | **Recommended Self-Hosted Option** (zero cold-start lag) |

### 4. Redis (Rate Limit + L2 Cache + Celery Broker)

| Option | Free / Entry Tier | Compatibility Notice | Persistence & Memory | Verdict |
|---|---|---|---|---|
| **Upstash Redis** | Free (`500k` commands/month, TLS `rediss://`) | Works cleanly for Rate Limiting + Cache; watch free command quota with Celery `BRPOP` polling (`broker_transport_options`) | Serverless per-request persistence + eviction | **Best Zero-Cost Managed Redis** for light portfolio traffic (use polling interval tuning) |
| **Render Key Value / Railway Redis** | Free small tier (ephemeral/limited) or `$5–$10/mo` | Standard TCP/TLS Redis, zero Celery polling command billing quirks | `noeviction` vs `volatile-lru` configurable | Best if running high-throughput Celery workers |
| **Internal Redis 7 (`docker-compose.prod.yml`)** | Included in VPS cost | `--requirepass`, AOF persistence, `--maxmemory 256mb`, `--maxmemory-policy volatile-lru` | Volume `redis_prod_data` | **Best Reliability/Cost** when self-hosted |

---

## Selected Recommended Architectures

### Option A (Zero-to-Low Cost Cloud PaaS): **Vercel + Render + Neon + Render Key Value / Upstash**
- **Frontend**: Vercel Free (`frontend/vercel.json`) — zero cost, instant HTTPS CDN, immutable asset caching.
- **API + Worker + Redis + Postgres**: Render Blueprint (`infrastructure/deploy/render.yaml`) — declarative IaC running `backend.prod.Dockerfile`, dedicated `preDeployCommand` for `alembic upgrade head`, separate `querylens-worker` background service, and Neon / Render Postgres (`APP_DB_SSLMODE=require`).
- **Important Cross-Origin Cookie Note**:
  - When Vercel (`*.vercel.app`) calls Render (`*.onrender.com`) directly, browsers treat requests as **cross-site**, requiring either:
    1. Custom subdomains under one domain (`app.yourdomain.com` + `api.yourdomain.com`) with `COOKIE_SAMESITE=lax`, `COOKIE_SECURE=true` (**strongly recommended**), OR
    2. Reverse proxy `/api/*` rewrite on Vercel to Render so frontend and `/api` share the same origin, OR `COOKIE_SAMESITE=none`, `COOKIE_SECURE=true`, `CORS_ORIGINS=https://your-app.vercel.app`.

### Option B (Self-Hosted Full-Stack Local / Single VPS Alternative): **`docker-compose.prod.yml`**
- Runs the complete 6-service production stack (`app-postgres`, `demo-postgres`, authenticated `redis`, `migrator`, multi-worker `backend`, Celery `worker`, hardened static Nginx `frontend`) behind a TLS reverse proxy (Caddy/Cloudflare Tunnel/host Nginx) on a single `$4–$6/mo` VPS or local machine with automated `pg_dump` backups.

---

## Provider Configurations Prepared in Repository

- `infrastructure/deploy/render.yaml`: Render Blueprint for `querylens-api`, `querylens-worker`, managed PostgreSQL, and managed Key Value / Redis (`sync: false` for all secrets).
- `frontend/vercel.json`: Static SPA rewrite + security response headers for Vercel deployments.
- `docker-compose.prod.yml` + `.env.production.example`: Local/VPS production deployment option.

---

## Manual Approval Checklist (Required Before Remote Provisioning)

1. Approve chosen architecture (**Option A: Vercel + Render/Neon** vs **Option B: Single VPS with Docker Compose**) and acceptable monthly budget (`$0` vs `~$5–$14/mo`).
2. Approve custom domain / DNS setup (recommended for same-site `HttpOnly` refresh cookies).
3. Supply & store runtime secrets directly in provider dashboards / GitHub Environment `production` secrets (`JWT_SECRET_KEY`, `CREDENTIAL_ENCRYPTION_KEY`, DB owner & restricted runtime passwords, Redis password).
4. Confirm GitHub `production` deployment environment protection rule (required reviewer sign-off).
