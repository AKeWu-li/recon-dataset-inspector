import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def make_alembic_config(tmp_db_path, monkeypatch):
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    monkeypatch.setenv("ALEMBIC_DATABASE_URL", f"sqlite:///{tmp_db_path}")
    return config


def inspect_db(tmp_db_path):
    engine = create_engine(f"sqlite:///{tmp_db_path}")
    try:
        return engine, inspect(engine)
    except Exception:
        engine.dispose()
        raise


def column_names(inspector, table_name):
    return {column["name"] for column in inspector.get_columns(table_name)}


def index_names(inspector, table_name):
    return {index["name"] for index in inspector.get_indexes(table_name)}


def has_unique_index_or_constraint(inspector, table_name, name):
    unique_names = {
        constraint["name"]
        for constraint in inspector.get_unique_constraints(table_name)
        if constraint.get("name")
    }
    index_unique_names = {
        index["name"]
        for index in inspector.get_indexes(table_name)
        if index.get("unique") and index.get("name")
    }
    return name in unique_names or name in index_unique_names


def has_foreign_key(inspector, table_name, constrained_columns, referred_table, referred_columns):
    for foreign_key in inspector.get_foreign_keys(table_name):
        if (
            foreign_key.get("constrained_columns") == constrained_columns
            and foreign_key.get("referred_table") == referred_table
            and foreign_key.get("referred_columns") == referred_columns
        ):
            return True

    return False


def assert_recovery_schema(inspector):
    table_names = set(inspector.get_table_names())
    assert {
        "users",
        "jobs",
        "agent_conversations",
        "job_batches",
        "alembic_version",
    }.issubset(table_names)

    jobs_columns = column_names(inspector, "jobs")
    for column_name in [
        "user_id",
        "idempotency_key",
        "input_fingerprint",
        "normalized_input_path",
        "normalized_output_path",
        "pipeline_version",
        "batch_size",
        "current_step",
        "total_batches",
        "completed_batches",
        "attempt_count",
        "last_error",
        "started_at",
        "finished_at",
    ]:
        assert column_name in jobs_columns

    batch_columns = column_names(inspector, "job_batches")
    for column_name in [
        "id",
        "job_id",
        "step_name",
        "batch_index",
        "batch_key",
        "input_hash",
        "status",
        "artifact_uri",
        "attempt_count",
        "last_error",
        "started_at",
        "finished_at",
        "created_at",
        "updated_at",
    ]:
        assert column_name in batch_columns

    assert "ix_jobs_user_id" in index_names(inspector, "jobs")
    assert "ix_jobs_normalized_output_path" in index_names(inspector, "jobs")
    assert has_unique_index_or_constraint(
        inspector,
        "jobs",
        "uq_jobs_user_id_idempotency_key",
    )
    assert has_unique_index_or_constraint(
        inspector,
        "jobs",
        "uq_jobs_normalized_output_path",
    )
    assert has_unique_index_or_constraint(
        inspector,
        "job_batches",
        "uq_job_batches_job_step_batch",
    )
    assert has_foreign_key(
        inspector,
        "jobs",
        ["user_id"],
        "users",
        ["id"],
    )
    assert has_foreign_key(
        inspector,
        "job_batches",
        ["job_id"],
        "jobs",
        ["id"],
    )


def test_alembic_empty_db_upgrade_creates_complete_schema(tmp_path, monkeypatch):
    tmp_db_path = tmp_path / "empty_upgrade.db"
    config = make_alembic_config(tmp_db_path, monkeypatch)

    command.upgrade(config, "head")

    engine, inspector = inspect_db(tmp_db_path)
    try:
        assert_recovery_schema(inspector)
    finally:
        engine.dispose()


def create_legacy_database(tmp_db_path):
    connection = sqlite3.connect(tmp_db_path)
    try:
        connection.executescript(
            """
            CREATE TABLE users (
                id INTEGER NOT NULL,
                username VARCHAR NOT NULL,
                hashed_password VARCHAR NOT NULL,
                is_active BOOLEAN,
                created_at DATETIME,
                PRIMARY KEY (id)
            );
            CREATE UNIQUE INDEX ix_users_username ON users (username);
            CREATE INDEX ix_users_id ON users (id);

            CREATE TABLE jobs (
                id INTEGER NOT NULL,
                input_path VARCHAR NOT NULL,
                output_path VARCHAR NOT NULL,
                blur_threshold FLOAT,
                status VARCHAR,
                message TEXT,
                created_at DATETIME,
                updated_at DATETIME,
                celery_task_id VARCHAR,
                PRIMARY KEY (id)
            );
            CREATE INDEX ix_jobs_id ON jobs (id);

            CREATE TABLE agent_conversations (
                id INTEGER NOT NULL,
                job_id INTEGER,
                question TEXT NOT NULL,
                answer TEXT NOT NULL,
                answer_source VARCHAR,
                llm_provider VARCHAR,
                llm_model VARCHAR,
                llm_error TEXT,
                created_at DATETIME,
                PRIMARY KEY (id)
            );
            CREATE INDEX ix_agent_conversations_id ON agent_conversations (id);
            CREATE INDEX ix_agent_conversations_job_id ON agent_conversations (job_id);

            CREATE TABLE alembic_version (
                version_num VARCHAR(32) NOT NULL,
                CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
            );
            INSERT INTO alembic_version (version_num) VALUES ('8b5e919047df');

            INSERT INTO users (
                id,
                username,
                hashed_password,
                is_active,
                created_at
            ) VALUES (
                1,
                'legacy',
                'hash',
                1,
                '2026-01-01 00:00:00'
            );
            INSERT INTO jobs (
                id,
                input_path,
                output_path,
                blur_threshold,
                status,
                message,
                created_at,
                updated_at,
                celery_task_id
            ) VALUES (
                1,
                'dataset/images',
                'output/legacy',
                100,
                'registered',
                'legacy job',
                '2026-01-01 00:00:00',
                '2026-01-01 00:00:00',
                NULL
            );
            INSERT INTO agent_conversations (
                id,
                job_id,
                question,
                answer,
                answer_source,
                created_at
            ) VALUES (
                1,
                1,
                'question',
                'answer',
                'rule_based',
                '2026-01-01 00:00:00'
            );
            """
        )
        connection.commit()
    finally:
        connection.close()


def row_counts(tmp_db_path):
    engine = create_engine(f"sqlite:///{tmp_db_path}")
    try:
        with engine.connect() as connection:
            return {
                "users": connection.execute(text("SELECT COUNT(*) FROM users")).scalar_one(),
                "jobs": connection.execute(text("SELECT COUNT(*) FROM jobs")).scalar_one(),
                "agent_conversations": connection.execute(
                    text("SELECT COUNT(*) FROM agent_conversations")
                ).scalar_one(),
            }
    finally:
        engine.dispose()


def test_alembic_legacy_db_upgrade_preserves_rows(tmp_path, monkeypatch):
    tmp_db_path = tmp_path / "legacy_upgrade.db"
    create_legacy_database(tmp_db_path)
    before_counts = row_counts(tmp_db_path)
    config = make_alembic_config(tmp_db_path, monkeypatch)

    command.upgrade(config, "head")

    after_counts = row_counts(tmp_db_path)
    assert after_counts == before_counts

    engine, inspector = inspect_db(tmp_db_path)
    try:
        assert_recovery_schema(inspector)
    finally:
        engine.dispose()


def test_alembic_recovery_migration_downgrade_on_temp_db(tmp_path, monkeypatch):
    tmp_db_path = tmp_path / "downgrade.db"
    config = make_alembic_config(tmp_db_path, monkeypatch)

    command.upgrade(config, "head")
    command.downgrade(config, "8b5e919047df")

    engine, inspector = inspect_db(tmp_db_path)
    try:
        table_names = set(inspector.get_table_names())
        assert {"users", "jobs", "agent_conversations"}.issubset(table_names)
        assert "job_batches" not in table_names

        jobs_columns = column_names(inspector, "jobs")
        assert "user_id" not in jobs_columns
        assert "idempotency_key" not in jobs_columns
        assert "current_step" not in jobs_columns
    finally:
        engine.dispose()


def test_migration_schema_contains_foreign_keys(tmp_path, monkeypatch):
    tmp_db_path = tmp_path / "foreign_keys.db"
    config = make_alembic_config(tmp_db_path, monkeypatch)

    command.upgrade(config, "head")

    engine, inspector = inspect_db(tmp_db_path)
    try:
        assert has_foreign_key(
            inspector,
            "jobs",
            ["user_id"],
            "users",
            ["id"],
        )
        assert has_foreign_key(
            inspector,
            "job_batches",
            ["job_id"],
            "jobs",
            ["id"],
        )
    finally:
        engine.dispose()


def test_migration_existing_incomplete_job_batches_fails_fast(
    tmp_path,
    monkeypatch,
):
    tmp_db_path = tmp_path / "incomplete_job_batches.db"
    create_legacy_database(tmp_db_path)

    connection = sqlite3.connect(tmp_db_path)
    try:
        connection.executescript(
            """
            CREATE TABLE job_batches (
                id INTEGER NOT NULL,
                job_id INTEGER NOT NULL,
                PRIMARY KEY (id)
            );
            """
        )
        connection.commit()
    finally:
        connection.close()

    config = make_alembic_config(tmp_db_path, monkeypatch)

    with pytest.raises(Exception, match="job_batches"):
        command.upgrade(config, "head")


def test_migration_downgrade_preserves_legacy_business_tables(
    tmp_path,
    monkeypatch,
):
    tmp_db_path = tmp_path / "legacy_downgrade.db"
    create_legacy_database(tmp_db_path)
    before_counts = row_counts(tmp_db_path)
    config = make_alembic_config(tmp_db_path, monkeypatch)

    command.upgrade(config, "head")
    command.downgrade(config, "8b5e919047df")

    after_counts = row_counts(tmp_db_path)
    assert after_counts == before_counts

    engine, inspector = inspect_db(tmp_db_path)
    try:
        table_names = set(inspector.get_table_names())
        assert {"users", "jobs", "agent_conversations"}.issubset(table_names)
        assert "job_batches" not in table_names

        jobs_columns = column_names(inspector, "jobs")
        assert "user_id" not in jobs_columns
        assert "idempotency_key" not in jobs_columns
        assert "normalized_output_path" not in jobs_columns
    finally:
        engine.dispose()


def test_migration_downgrade_then_upgrade_succeeds(tmp_path, monkeypatch):
    tmp_db_path = tmp_path / "downgrade_then_upgrade.db"
    create_legacy_database(tmp_db_path)
    before_counts = row_counts(tmp_db_path)
    config = make_alembic_config(tmp_db_path, monkeypatch)

    command.upgrade(config, "head")
    command.downgrade(config, "8b5e919047df")
    command.upgrade(config, "head")

    after_counts = row_counts(tmp_db_path)
    assert after_counts == before_counts

    engine, inspector = inspect_db(tmp_db_path)
    try:
        assert_recovery_schema(inspector)
    finally:
        engine.dispose()
