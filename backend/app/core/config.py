"""Application configuration loaded from environment variables."""

from functools import lru_cache
from urllib.parse import quote_plus

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime configuration for QueryLens API and workers."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: str = Field(default="development")
    app_name: str = Field(default="QueryLens")
    app_version: str = Field(default="0.1.0")
    api_v1_prefix: str = Field(default="/api/v1")
    log_level: str = Field(default="INFO")

    # Application database (control plane)
    app_db_host: str = Field(default="localhost")
    app_db_port: int = Field(default=5432)
    app_db_name: str = Field(default="querylens_app")
    app_db_user: str = Field(default="querylens")
    app_db_password: str = Field(default="")
    app_database_url_override: str | None = Field(default=None, alias="APP_DATABASE_URL")

    # Controlled demo target database (data plane)
    demo_db_host: str = Field(default="localhost")
    demo_db_port: int = Field(default=5433)
    demo_db_name: str = Field(default="querylens_demo")
    demo_db_readonly_user: str = Field(default="querylens_readonly")
    demo_db_readonly_password: str = Field(default="")
    demo_database_url_override: str | None = Field(default=None, alias="DEMO_DATABASE_URL")

    # Redis & Celery
    redis_url: str = Field(default="redis://localhost:6379/0")
    celery_broker_url: str = Field(default="redis://localhost:6379/0")
    celery_result_backend: str = Field(default="redis://localhost:6379/1")

    # Security & encryption
    credential_encryption_key: str = Field(default="")
    jwt_secret_key: str = Field(default="")
    jwt_algorithm: str = Field(default="HS256")
    access_token_expire_minutes: int = Field(default=30)
    refresh_token_expire_days: int = Field(default=7)

    # Target query execution guardrails
    allowed_target_hosts: str = Field(default="demo-postgres,localhost,127.0.0.1")
    query_statement_timeout_ms: int = Field(default=5000, ge=100, le=30000)
    query_lock_timeout_ms: int = Field(default=1000, ge=50, le=10000)
    max_sql_length: int = Field(default=20000, ge=100, le=100000)

    # CORS
    cors_origins: str = Field(default="http://localhost:5173,http://localhost:8080")

    @property
    def app_database_url(self) -> str:
        """SQLAlchemy psycopg3 URL for the Application PostgreSQL database."""
        if self.app_database_url_override:
            return self.app_database_url_override
        user = quote_plus(self.app_db_user)
        password = quote_plus(self.app_db_password)
        return (
            f"postgresql+psycopg://{user}:{password}"
            f"@{self.app_db_host}:{self.app_db_port}/{self.app_db_name}"
        )

    @property
    def demo_database_url(self) -> str:
        """SQLAlchemy psycopg3 URL for the Controlled Demo Target database (read-only role)."""
        if self.demo_database_url_override:
            return self.demo_database_url_override
        user = quote_plus(self.demo_db_readonly_user)
        password = quote_plus(self.demo_db_readonly_password)
        return (
            f"postgresql+psycopg://{user}:{password}"
            f"@{self.demo_db_host}:{self.demo_db_port}/{self.demo_db_name}"
        )

    @property
    def demo_psycopg_conninfo(self) -> str:
        """Raw psycopg3 connection URI for controlled read-only target inspection."""
        if self.demo_database_url_override:
            return self.demo_database_url_override.replace("postgresql+psycopg://", "postgresql://")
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


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
