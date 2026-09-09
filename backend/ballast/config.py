"""Centralised, environment-driven configuration (12-factor)."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

INSECURE_DEFAULT_SECRET = "dev-only-insecure-secret-change-me-0123456789"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="BALLAST_", extra="ignore")

    env: str = "development"
    app_name: str = "Ballast AI"
    log_level: str = "INFO"
    log_json: bool = True

    # Data stores
    database_url: str = "postgresql+asyncpg://ballast:ballast@localhost:5432/ballast"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    redis_url: str = "redis://localhost:6379/0"

    # Temporal
    temporal_host: str = "localhost:7233"
    temporal_namespace: str = "default"
    temporal_ui_url: str = "http://localhost:8080"
    task_queue_main: str = "ballast-main"
    task_queue_ai: str = "ballast-ai"
    worker_max_concurrent_activities: int = 50
    worker_ai_max_concurrent_activities: int = 2
    worker_metrics_port: int = 9100

    # Security
    jwt_secret: str = INSECURE_DEFAULT_SECRET
    jwt_algorithm: str = "HS256"
    access_token_ttl_minutes: int = 30
    refresh_token_ttl_days: int = 7
    encryption_key: str = ""  # Fernet key. Derived from jwt_secret when empty (dev only).
    cookie_secure: bool = False
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173", "http://localhost:3000"])
    rate_limit_login_per_minute: int = 10
    rate_limit_api_per_minute: int = 1200
    enforce_segregation_of_duties: bool = True

    # Storage
    storage_dir: str = "./data/documents"
    max_upload_mb: int = 10

    # AI
    llm_provider: str = "ollama"  # ollama | openai | heuristic
    llm_fallback: str = "heuristic"  # heuristic | none
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"
    openai_base_url: str = "https://api.groq.com/openai/v1"
    openai_api_key: str = ""
    openai_model: str = "llama-3.1-8b-instant"
    llm_timeout_seconds: float = 120.0
    llm_max_document_chars: int = 12000
    agent_llm_timeout_seconds: float = 20.0  # per-turn budget for live conversations

    # Sandbox / mock external systems
    mock_services_url: str = "http://localhost:9000"
    mock_api_key: str = "mock-integration-key"

    # Demo
    seed_demo_data: bool = True
    demo_password: str = "Demo@12345"

    @property
    def is_production(self) -> bool:
        return self.env.lower() == "production"

    def assert_safe_for_production(self) -> None:
        if not self.is_production:
            return
        problems = []
        if self.jwt_secret == INSECURE_DEFAULT_SECRET or len(self.jwt_secret) < 32:
            problems.append("BALLAST_JWT_SECRET must be set to a random value of at least 32 characters")
        if not self.encryption_key:
            problems.append("BALLAST_ENCRYPTION_KEY must be set (Fernet key)")
        if not self.cookie_secure:
            problems.append("BALLAST_COOKIE_SECURE must be true behind HTTPS")
        if problems:
            raise RuntimeError("Unsafe production configuration: " + "; ".join(problems))


@lru_cache
def get_settings() -> Settings:
    return Settings()
