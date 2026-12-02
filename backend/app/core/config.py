"""Application configuration loaded from environment variables."""

from dataclasses import dataclass
from functools import lru_cache
from typing import Literal
from urllib.parse import parse_qs, quote_plus, unquote, urlsplit

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


@dataclass(frozen=True, slots=True)
class DemoConnectionSpec:
    """Resolved target demo DB connection attributes derived from URL or discrete fields."""

    host: str
    port: int
    database_name: str
    username: str
    password: str
    ssl_mode: str


def _normalize_sqlalchemy_psycopg_url(raw_url: str) -> str:
    """Ensure standard postgres:// / postgresql:// PaaS URLs use the psycopg3 dialect."""
    cleaned = raw_url.strip()
    if cleaned.startswith("postgres://"):
        return "postgresql+psycopg://" + cleaned[len("postgres://") :]
    if cleaned.startswith("postgresql://"):
        return "postgresql+psycopg://" + cleaned[len("postgresql://") :]
    return cleaned


class Settings(BaseSettings):
    """Typed runtime configuration for QueryLens API and workers."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        populate_by_name=True,
    )

    app_env: str = Field(default="development")
    app_name: str = Field(default="QueryLens")
    app_version: str = Field(default="0.1.0")
    api_v1_prefix: str = Field(default="/api/v1")
    log_level: str = Field(default="INFO")
    expose_api_docs: bool = Field(default=True)
    db_pool_size: int = Field(default=10, ge=1, le=100)
    db_max_overflow: int = Field(default=20, ge=0, le=100)
    db_pool_recycle: int = Field(default=1800, ge=60, le=86400)
    db_pool_timeout: int = Field(default=30, ge=5, le=120)
    app_db_sslmode: str | None = Field(default=None)
    demo_db_sslmode: str | None = Field(default=None)
    metrics_bearer_token: str = Field(default="")

    # Application database (control plane — owner for migrations, restricted role for runtime)
    app_db_host: str = Field(default="localhost")
    app_db_port: int = Field(default=5432)
    app_db_name: str = Field(default="querylens_app")
    app_db_user: str = Field(default="querylens")
    app_db_password: str = Field(default="")
    app_database_url_override: str | None = Field(default=None, alias="APP_DATABASE_URL")
    app_runtime_db_user: str = Field(default="querylens_runtime")
    app_runtime_db_password: str = Field(default="")
    app_runtime_database_url_override: str | None = Field(
        default=None, alias="APP_RUNTIME_DATABASE_URL"
    )

    # Controlled demo target database (data plane)
    demo_db_host: str = Field(default="localhost")
    demo_db_port: int = Field(default=5433)
    demo_db_name: str = Field(default="querylens_demo")
    demo_db_readonly_user: str = Field(default="querylens_readonly")
    demo_db_readonly_password: str = Field(default="")
    demo_database_url_override: str | None = Field(default=None, alias="DEMO_DATABASE_URL")

    # Redis, Celery & Execution Mode
    redis_enabled: bool = Field(default=True)
    redis_url: str = Field(default="redis://localhost:6379/0")
    celery_enabled: bool = Field(default=True)
    celery_broker_url: str = Field(default="redis://localhost:6379/0")
    celery_result_backend: str = Field(default="redis://localhost:6379/1")
    query_execution_mode: Literal["celery", "free_demo"] = Field(default="celery")
    free_demo_max_concurrent_jobs: int = Field(default=2, ge=1, le=8)
    free_demo_job_timeout_seconds: int = Field(default=15, ge=5, le=45)
    rate_limit_in_memory_fallback: bool = Field(default=True)

    # Security & encryption
    credential_encryption_key: str = Field(default="")
    jwt_secret_key: str = Field(default="")
    jwt_algorithm: str = Field(default="HS256")
    jwt_issuer: str = Field(default="querylens-api")
    jwt_audience: str = Field(default="querylens-app")
    access_token_expire_minutes: int = Field(default=30, ge=1, le=120)
    refresh_token_expire_days: int = Field(default=7, ge=1, le=90)
    refresh_cookie_name: str = Field(default="ql_refresh_token")
    cookie_secure: bool = Field(default=False)
    cookie_samesite: Literal["lax", "strict", "none"] = Field(default="lax")
    auth_password_min_length: int = Field(default=10, ge=8, le=128)

    # API hardening & distributed rate limiting
    rate_limit_enabled: bool = Field(default=True)
    rate_limit_auth_requests: int = Field(default=10, ge=1, le=1000)
    rate_limit_auth_window_seconds: int = Field(default=60, ge=1, le=3600)
    rate_limit_api_requests: int = Field(default=120, ge=1, le=10000)
    rate_limit_api_window_seconds: int = Field(default=60, ge=1, le=3600)
    rate_limit_heavy_requests: int = Field(default=20, ge=1, le=1000)
    rate_limit_heavy_window_seconds: int = Field(default=60, ge=1, le=3600)
    rate_limit_fail_open: bool = Field(default=True)
    rate_limit_auth_fail_closed: bool = Field(default=False)
    trusted_proxy_ips: str = Field(default="")
    max_request_body_bytes: int = Field(default=1_048_576, ge=1024, le=10_485_760)

    # Target query execution guardrails
    allowed_target_hosts: str = Field(default="demo-postgres,localhost,127.0.0.1")
    query_statement_timeout_ms: int = Field(default=5000, ge=100, le=30000)
    query_lock_timeout_ms: int = Field(default=1000, ge=50, le=10000)
    max_sql_length: int = Field(default=20000, ge=100, le=100000)

    # CORS
    cors_origins: str = Field(default="http://localhost:5173,http://localhost:8080")

    @property
    def app_database_url(self) -> str:
        """SQLAlchemy psycopg3 URL for the Application PostgreSQL database (migrations/admin)."""
        if self.app_database_url_override:
            return _normalize_sqlalchemy_psycopg_url(self.app_database_url_override)
        user = quote_plus(self.app_db_user)
        password = quote_plus(self.app_db_password)
        return (
            f"postgresql+psycopg://{user}:{password}"
            f"@{self.app_db_host}:{self.app_db_port}/{self.app_db_name}"
        )

    @property
    def app_runtime_database_url(self) -> str:
        """SQLAlchemy psycopg3 URL for non-superuser runtime DB operations (enforces RLS)."""
        if self.app_runtime_database_url_override:
            return _normalize_sqlalchemy_psycopg_url(self.app_runtime_database_url_override)
        if self.app_runtime_db_password:
            user = quote_plus(self.app_runtime_db_user)
            password = quote_plus(self.app_runtime_db_password)
            return (
                f"postgresql+psycopg://{user}:{password}"
                f"@{self.app_db_host}:{self.app_db_port}/{self.app_db_name}"
            )
        return self.app_database_url

    @property
    def uses_restricted_runtime_role(self) -> bool:
        """Return True when runtime traffic is configured with non-owner/non-superuser creds."""
        return bool(self.app_runtime_database_url_override or self.app_runtime_db_password)

    @property
    def uses_celery(self) -> bool:
        """Return True when background Celery execution is enabled."""
        return self.query_execution_mode == "celery" and self.celery_enabled

    @property
    def uses_redis(self) -> bool:
        """Return True when Redis caching/rate limiting is enabled with a non-empty URL."""
        return self.redis_enabled and bool(self.redis_url.strip())

    @property
    def resolved_demo_connection(self) -> DemoConnectionSpec:
        """Resolve demo DB host/port/db/user/password/sslmode from override URL or split fields."""
        if self.demo_database_url_override:
            normalized = _normalize_sqlalchemy_psycopg_url(self.demo_database_url_override)
            raw_uri = normalized.replace("postgresql+psycopg://", "postgresql://")
            parsed = urlsplit(raw_uri)
            qs = parse_qs(parsed.query)
            ssl_mode = (
                (qs.get("sslmode", [None])[0])
                or (self.demo_db_sslmode.strip() if self.demo_db_sslmode else None)
                or "prefer"
            )
            return DemoConnectionSpec(
                host=parsed.hostname or self.demo_db_host,
                port=int(parsed.port or 5432),
                database_name=(parsed.path.lstrip("/") or self.demo_db_name),
                username=unquote(parsed.username or self.demo_db_readonly_user),
                password=unquote(parsed.password or self.demo_db_readonly_password),
                ssl_mode=str(ssl_mode),
            )
        return DemoConnectionSpec(
            host=self.demo_db_host,
            port=self.demo_db_port,
            database_name=self.demo_db_name,
            username=self.demo_db_readonly_user,
            password=self.demo_db_readonly_password,
            ssl_mode=(self.demo_db_sslmode.strip() if self.demo_db_sslmode else None) or "prefer",
        )

    @property
    def demo_database_url(self) -> str:
        """SQLAlchemy psycopg3 URL for the Controlled Demo Target database (read-only role)."""
        if self.demo_database_url_override:
            return _normalize_sqlalchemy_psycopg_url(self.demo_database_url_override)
        spec = self.resolved_demo_connection
        user = quote_plus(spec.username)
        password = quote_plus(spec.password)
        return (
            f"postgresql+psycopg://{user}:{password}@{spec.host}:{spec.port}/{spec.database_name}"
        )

    @property
    def demo_psycopg_conninfo(self) -> str:
        """Raw psycopg3 connection URI for controlled read-only target inspection."""
        if self.demo_database_url_override:
            normalized = _normalize_sqlalchemy_psycopg_url(self.demo_database_url_override)
            return normalized.replace("postgresql+psycopg://", "postgresql://")
        user = quote_plus(self.demo_db_readonly_user)
        password = quote_plus(self.demo_db_readonly_password)
        return (
            f"postgresql://{user}:{password}"
            f"@{self.demo_db_host}:{self.demo_db_port}/{self.demo_db_name}"
        )

    @property
    def allowed_target_hosts_set(self) -> set[str]:
        """Normalized set of explicitly allowlisted target PostgreSQL hostnames."""
        return {h.strip().lower() for h in self.allowed_target_hosts.split(",") if h.strip()}

    @property
    def cors_origins_list(self) -> list[str]:
        """Configured CORS allowed origins."""
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def trusted_proxy_ips_set(self) -> set[str]:
        """Explicitly trusted reverse-proxy peer IPs permitted to supply X-Forwarded-For."""
        return {ip.strip() for ip in self.trusted_proxy_ips.split(",") if ip.strip()}


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
