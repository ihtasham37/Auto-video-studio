"""Ordered, idempotent database schema migrations and legacy SQLite upgrade support."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

from sqlalchemy import Connection, Engine, inspect, text
from sqlalchemy.sql.schema import Column, Table


@dataclass(frozen=True, slots=True)
class MigrationStep:
    """Single ordered schema migration step."""

    version: str
    description: str
    tables: tuple[str, ...]
    upgrade_fn: Callable[[Connection], None] | None = None


def _ensure_tables(conn: Connection, table_names: tuple[str, ...]) -> None:
    from app.db.base import Base

    for name in table_names:
        table: Table | None = Base.metadata.tables.get(name)
        if table is not None:
            table.create(bind=conn, checkfirst=True)


def _sqlite_default_sql(col: Column) -> str | None:
    """Return a safe SQL literal default for ALTER TABLE ADD COLUMN on SQLite."""
    if col.default is not None and col.default.is_scalar:
        arg = col.default.arg
        if isinstance(arg, bool):
            return "1" if arg else "0"
        if isinstance(arg, (int, float)):
            return str(arg)
        if isinstance(arg, str):
            escaped = arg.replace("'", "''")
            return f"'{escaped}'"
    if col.server_default is not None:
        return str(col.server_default.arg)
    type_str = str(col.type).upper()
    if "JSON" in type_str:
        return "'{}'"
    if "BOOL" in type_str:
        return "0"
    if "INT" in type_str:
        return "0"
    if "FLOAT" in type_str or "REAL" in type_str or "NUMERIC" in type_str:
        return "0.0"
    if "TEXT" in type_str or "VARCHAR" in type_str or "CHAR" in type_str:
        return "''"
    if col.nullable:
        return "NULL"
    return None


def _reconcile_missing_columns(conn: Connection) -> list[str]:
    """Safely add any missing ORM columns on pre-existing SQLite tables without data loss."""
    from app.db.base import Base

    if conn.dialect.name != "sqlite":
        return []

    added: list[str] = []
    inspector = inspect(conn)
    existing_tables = set(inspector.get_table_names())
    dialect = conn.dialect

    for table_name, table in Base.metadata.tables.items():
        if table_name not in existing_tables:
            continue
        existing_cols = {col_info["name"] for col_info in inspector.get_columns(table_name)}
        for col in table.columns:
            if col.name in existing_cols:
                continue
            col_type_sql = col.type.compile(dialect=dialect)
            if col.nullable:
                stmt = f'ALTER TABLE "{table_name}" ADD COLUMN "{col.name}" {col_type_sql}'
            else:
                default_sql = _sqlite_default_sql(col)
                if default_sql is None:
                    stmt = f'ALTER TABLE "{table_name}" ADD COLUMN "{col.name}" {col_type_sql}'
                else:
                    stmt = (
                        f'ALTER TABLE "{table_name}" ADD COLUMN "{col.name}" '
                        f"{col_type_sql} NOT NULL DEFAULT {default_sql}"
                    )
            conn.execute(text(stmt))
            added.append(f"{table_name}.{col.name}")

    return added


def _phase12_verify_and_upgrade(conn: Connection) -> None:
    """Create any missing tables/indexes, backfill columns on legacy DBs, and verify FK integrity."""
    from app.db.base import Base

    Base.metadata.create_all(bind=conn, checkfirst=True)
    _reconcile_missing_columns(conn)
    if conn.dialect.name == "sqlite":
        violations = conn.execute(text("PRAGMA foreign_key_check")).fetchall()
        if violations:
            raise RuntimeError(
                f"SQLite foreign_key_check failed during migration 0008 with {len(violations)} violation(s)."
            )


MIGRATIONS: tuple[MigrationStep, ...] = (
    MigrationStep(
        version="0001_phase1_foundation",
        description="Core projects, production jobs, stage progress, assets, and recovery checkpoints",
        tables=(
            "projects",
            "production_jobs",
            "project_stages",
            "project_assets",
            "checkpoints",
        ),
    ),
    MigrationStep(
        version="0002_phase6_model_manager",
        description="Custom AI models, cache entries, download/load operations, GPU reservations, fallbacks",
        tables=(
            "custom_models",
            "model_cache_entries",
            "model_operations",
            "loaded_model_instances",
            "gpu_resource_reservations",
            "model_fallback_configs",
        ),
    ),
    MigrationStep(
        version="0003_phase7_script_voice",
        description="Versioned scripts, script sections, voice generation jobs/sections, audio assets, worker tasks",
        tables=(
            "scripts",
            "script_sections",
            "script_versions",
            "voice_generation_jobs",
            "voice_generation_sections",
            "audio_assets",
            "agent_worker_tasks",
        ),
    ),
    MigrationStep(
        version="0004_phase8_visual_generation",
        description="Visual scenes, prompt versions, generation jobs/attempts, model executions, scene assets",
        tables=(
            "visual_scenes",
            "scene_prompt_versions",
            "visual_generation_jobs",
            "visual_generation_attempts",
            "visual_model_executions",
            "scene_assets",
        ),
    ),
    MigrationStep(
        version="0005_phase9_video_editor",
        description="Editor timelines, tracks, clips, transitions, overlays, subtitles, audio mix, renders",
        tables=(
            "editor_timelines",
            "editor_tracks",
            "timeline_clips",
            "timeline_transitions",
            "timeline_text_overlays",
            "timeline_subtitles",
            "audio_mix_settings",
            "editor_versions",
            "render_jobs",
            "render_attempts",
            "render_assets",
        ),
    ),
    MigrationStep(
        version="0006_phase10_thumbnail_youtube",
        description="Thumbnail designs/versions/assets, YouTube metadata, encrypted OAuth accounts, upload jobs",
        tables=(
            "thumbnail_designs",
            "thumbnail_versions",
            "thumbnail_assets",
            "youtube_metadata",
            "youtube_metadata_versions",
            "youtube_oauth_states",
            "youtube_account_connections",
            "youtube_upload_jobs",
            "youtube_publishing_records",
        ),
    ),
    MigrationStep(
        version="0007_phase11_workflow_orchestration",
        description="DAG workflow definitions, executions, stage runs, dependencies, approvals, audit events",
        tables=(
            "workflow_definitions",
            "workflow_definition_versions",
            "workflow_executions",
            "workflow_stage_executions",
            "workflow_dependencies",
            "workflow_approvals",
            "workflow_events",
            "workflow_attempts",
            "workflow_checkpoint_references",
        ),
    ),
    MigrationStep(
        version="0008_phase12_production_integration",
        description="Schema reconciliation, missing-column upgrade guard, and foreign-key integrity check",
        tables=(),
        upgrade_fn=_phase12_verify_and_upgrade,
    ),
)

CURRENT_SCHEMA_VERSION = MIGRATIONS[-1].version


def _ensure_migrations_table(conn: Connection) -> None:
    conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at TEXT NOT NULL
            )
            """
        )
    )


def run_migrations(engine: Engine) -> list[str]:
    """Apply all unapplied ordered schema migrations idempotently and return newly applied versions."""
    import app.db.models  # noqa: F401

    newly_applied: list[str] = []
    with engine.begin() as conn:
        _ensure_migrations_table(conn)
        applied_rows = conn.execute(text("SELECT version FROM schema_migrations")).fetchall()
        applied = {str(row[0]) for row in applied_rows}

        for step in MIGRATIONS:
            if step.tables:
                _ensure_tables(conn, step.tables)
            if step.version not in applied:
                if step.upgrade_fn is not None:
                    step.upgrade_fn(conn)
                conn.execute(
                    text(
                        "INSERT INTO schema_migrations (version, applied_at) VALUES (:version, :applied_at)"
                    ),
                    {
                        "version": step.version,
                        "applied_at": datetime.now(timezone.utc).isoformat(),
                    },
                )
                newly_applied.append(step.version)
            elif step.version == CURRENT_SCHEMA_VERSION:
                # Reconcile columns safely on already-initialized DBs if new columns were added
                _reconcile_missing_columns(conn)

    return newly_applied


def get_migration_status(engine: Engine) -> dict[str, object]:
    """Return ordered migration history and current schema verification status."""
    with engine.begin() as conn:
        _ensure_migrations_table(conn)
        rows = conn.execute(
            text("SELECT version, applied_at FROM schema_migrations ORDER BY version ASC")
        ).fetchall()
    applied_map = {str(r[0]): str(r[1]) for r in rows}
    return {
        "current_version": CURRENT_SCHEMA_VERSION,
        "up_to_date": all(step.version in applied_map for step in MIGRATIONS),
        "applied_count": len(applied_map),
        "expected_count": len(MIGRATIONS),
        "migrations": [
            {
                "version": step.version,
                "description": step.description,
                "applied": step.version in applied_map,
                "applied_at": applied_map.get(step.version),
            }
            for step in MIGRATIONS
        ],
    }
