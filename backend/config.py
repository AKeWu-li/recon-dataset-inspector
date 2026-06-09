import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]

TASK_QUEUE_MODE = os.getenv("TASK_QUEUE_MODE", "background")

PIPELINE_VERSION = os.getenv("PIPELINE_VERSION", "recovery-v0-stage1")


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)

    if value is None:
        return default

    return value.strip().lower() in {"1", "true", "yes", "on"}


def is_trusted_internal_mcp_enabled() -> bool:
    return _env_bool("ENABLE_TRUSTED_INTERNAL_MCP", False)


ENABLE_TRUSTED_INTERNAL_MCP = is_trusted_internal_mcp_enabled()

RECOVERY_BATCH_SIZE = int(
    os.getenv("RECOVERY_BATCH_SIZE", "50")
)

CELERY_BROKER_URL = os.getenv(
    "CELERY_BROKER_URL",
    "redis://localhost:6379/0"
)

CELERY_RESULT_BACKEND = os.getenv(
    "CELERY_RESULT_BACKEND",
    "redis://localhost:6379/1"
)

JWT_SECRET_KEY = os.getenv(
    "JWT_SECRET_KEY",
    "dev-secret-key-change-me"
)

JWT_ALGORITHM = os.getenv(
    "JWT_ALGORITHM",
    "HS256"
)

ACCESS_TOKEN_EXPIRE_MINUTES = int(
    os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60")
)
