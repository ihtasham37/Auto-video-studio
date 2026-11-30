"""DocuStudio_AI FastAPI application entry point."""

import sys
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

# Ensure monorepo root (containing agents/, utils/, storage/) and backend/ are importable
BACKEND_DIR = Path(__file__).resolve().parent
REPO_ROOT = BACKEND_DIR.parent
for path_entry in (str(REPO_ROOT), str(BACKEND_DIR)):
    if path_entry not in sys.path:
        sys.path.insert(0, path_entry)

from agents import get_agent_registry  # noqa: E402
from app.api.health import router as health_router  # noqa: E402
from app.api.v1.router import v1_router  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.config_validation import validate_runtime_configuration  # noqa: E402
from app.core.exceptions import register_exception_handlers  # noqa: E402
from app.core.logging import configure_logging, get_logger  # noqa: E402
from app.db.base import dispose_database_engines, get_session_factory, init_database  # noqa: E402
from app.services.checkpoint_service import resolve_project_storage  # noqa: E402
from app.services.recovery_service import RecoveryService  # noqa: E402


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """Initialize structured logging, config validation, SQLite persistence, startup recovery, and agents."""
    settings = get_settings()
    configure_logging(settings.log_level)
    application.state.started_at = datetime.now(timezone.utc)
    logger = get_logger("docustudio.startup")

    config_report = validate_runtime_configuration(settings)
    application.state.config_validation = config_report
    for warning_msg in config_report.get("warnings", []):
        logger.warning("Configuration warning: %s", warning_msg)
    for error_msg in config_report.get("errors", []):
        logger.error("Configuration error: %s", error_msg)
    if not config_report.get("valid", False) and settings.environment == "production":
        raise RuntimeError(
            "Fatal configuration errors in production: " + "; ".join(config_report.get("errors", []))
        )

    init_database(settings.database_url)
    storage = resolve_project_storage(settings)
    session_factory = get_session_factory(settings.database_url)
    with session_factory() as db:
        reconciled_count = RecoveryService(db, storage, settings).run_startup_recovery()
        if reconciled_count > 0:
            db.commit()

    registry = get_agent_registry()
    logger.info(
        "DocuStudio_AI backend started (%s, provider=%s, %d agents registered, %d jobs reconciled)",
        settings.phase,
        settings.runtime_provider,
        registry.count(),
        reconciled_count,
    )
    yield
    dispose_database_engines()
    logger.info("DocuStudio_AI backend shutting down")


def create_app() -> FastAPI:
    """Construct and configure the FastAPI application instance."""
    settings = get_settings()

    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Modular, recoverable, multi-agent AI YouTube video production studio backend.",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_origin_regex=settings.cors_allow_origin_regex or None,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Accept", "Authorization"],
    )

    register_exception_handlers(application)

    application.include_router(health_router)
    application.include_router(v1_router, prefix=settings.api_v1_prefix)

    return application


app = create_app()


if __name__ == "__main__":
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "main:app",
        host=settings.backend_host,
        port=settings.backend_port,
        reload=settings.environment == "development",
    )
