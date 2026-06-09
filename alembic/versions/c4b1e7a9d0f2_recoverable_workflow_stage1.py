"""recoverable workflow stage 1

Revision ID: c4b1e7a9d0f2
Revises: 8b5e919047df
Create Date: 2026-06-08 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c4b1e7a9d0f2"
down_revision: Union[str, Sequence[str], None] = "8b5e919047df"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _inspector():
    return sa.inspect(op.get_bind())


def _has_table(table_name: str) -> bool:
    return table_name in _inspector().get_table_names()


def _columns(table_name: str) -> set[str]:
    if not _has_table(table_name):
        return set()
    return {column["name"] for column in _inspector().get_columns(table_name)}


def _indexes(table_name: str) -> set[str]:
    if not _has_table(table_name):
        return set()
    return {index["name"] for index in _inspector().get_indexes(table_name)}


def _index_columns(table_name: str, index_name: str) -> tuple[str, ...] | None:
    for index in _inspector().get_indexes(table_name):
        if index.get("name") == index_name:
            return tuple(index.get("column_names") or [])

    return None


def _unique_constraints(table_name: str) -> set[str]:
    if not _has_table(table_name):
        return set()
    names = {
        constraint["name"]
        for constraint in _inspector().get_unique_constraints(table_name)
        if constraint.get("name")
    }
    for index in _inspector().get_indexes(table_name):
        if index.get("unique") and index.get("name"):
            names.add(index["name"])
    return names


def _unique_constraint_columns(table_name: str) -> set[tuple[str, ...]]:
    if not _has_table(table_name):
        return set()

    columns: set[tuple[str, ...]] = set()
    for constraint in _inspector().get_unique_constraints(table_name):
        column_names = constraint.get("column_names") or []
        columns.add(tuple(column_names))

    for index in _inspector().get_indexes(table_name):
        if index.get("unique"):
            columns.add(tuple(index.get("column_names") or []))

    return columns


def _foreign_keys(table_name: str) -> set[str]:
    if not _has_table(table_name):
        return set()
    return {
        foreign_key["name"]
        for foreign_key in _inspector().get_foreign_keys(table_name)
        if foreign_key.get("name")
    }


def _foreign_key_specs(table_name: str) -> set[tuple[tuple[str, ...], str, tuple[str, ...]]]:
    if not _has_table(table_name):
        return set()

    specs = set()
    for foreign_key in _inspector().get_foreign_keys(table_name):
        specs.add(
            (
                tuple(foreign_key.get("constrained_columns") or []),
                foreign_key.get("referred_table"),
                tuple(foreign_key.get("referred_columns") or []),
            )
        )

    return specs


def _has_unique_constraint(
    table_name: str,
    name: str,
    columns: tuple[str, ...],
) -> bool:
    return (
        name in _unique_constraints(table_name)
        or columns in _unique_constraint_columns(table_name)
    )


def _has_foreign_key(
    table_name: str,
    constrained_columns: tuple[str, ...],
    referred_table: str,
    referred_columns: tuple[str, ...],
) -> bool:
    return (
        constrained_columns,
        referred_table,
        referred_columns,
    ) in _foreign_key_specs(table_name)


def _fail_incomplete(table_name: str, details: str) -> None:
    raise RuntimeError(
        f"Existing table '{table_name}' is incomplete or incompatible: {details}. "
        "Back up the database and inspect the schema before rerunning this migration."
    )


def _require_columns(table_name: str, required_columns: set[str]) -> None:
    missing_columns = required_columns - _columns(table_name)
    if missing_columns:
        missing = ", ".join(sorted(missing_columns))
        _fail_incomplete(table_name, f"missing required columns: {missing}")


def _ensure_index(
    table_name: str,
    index_name: str,
    columns: list[str],
    unique: bool = False,
) -> None:
    if index_name in _indexes(table_name):
        existing_columns = None
        existing_unique = None
        for index in _inspector().get_indexes(table_name):
            if index.get("name") == index_name:
                existing_columns = tuple(index.get("column_names") or [])
                existing_unique = bool(index.get("unique"))
                break

        if existing_columns != tuple(columns):
            _fail_incomplete(
                table_name,
                f"index {index_name} has columns {existing_columns}, expected {tuple(columns)}",
            )
        if existing_unique != unique:
            _fail_incomplete(
                table_name,
                f"index {index_name} unique={existing_unique}, expected unique={unique}",
            )
        return

    op.create_index(index_name, table_name, columns, unique=unique)


def _create_users_table_if_missing() -> None:
    if _has_table("users"):
        _require_columns("users", {"id", "username", "hashed_password"})
        _ensure_index("users", "ix_users_id", ["id"], unique=False)
        return

    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("username", sa.String(), nullable=False),
        sa.Column("hashed_password", sa.String(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_users_id", "users", ["id"], unique=False)
    op.create_index("ix_users_username", "users", ["username"], unique=True)


def _create_jobs_table() -> None:
    op.create_table(
        "jobs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("input_path", sa.String(), nullable=False),
        sa.Column("output_path", sa.String(), nullable=False),
        sa.Column("blur_threshold", sa.Float(), nullable=True),
        sa.Column("idempotency_key", sa.String(), nullable=True),
        sa.Column("input_fingerprint", sa.String(), nullable=True),
        sa.Column("normalized_input_path", sa.String(), nullable=True),
        sa.Column("normalized_output_path", sa.String(), nullable=True),
        sa.Column("pipeline_version", sa.String(), nullable=True),
        sa.Column("batch_size", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("celery_task_id", sa.String(), nullable=True),
        sa.Column("current_step", sa.String(), nullable=True),
        sa.Column("total_batches", sa.Integer(), nullable=True),
        sa.Column("completed_batches", sa.Integer(), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_jobs_user_id_users",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "user_id",
            "idempotency_key",
            name="uq_jobs_user_id_idempotency_key",
        ),
        sa.UniqueConstraint(
            "normalized_output_path",
            name="uq_jobs_normalized_output_path",
        ),
    )
    op.create_index("ix_jobs_id", "jobs", ["id"], unique=False)
    op.create_index("ix_jobs_user_id", "jobs", ["user_id"], unique=False)
    op.create_index(
        "ix_jobs_normalized_output_path",
        "jobs",
        ["normalized_output_path"],
        unique=False,
    )


def _create_agent_conversations_table() -> None:
    op.create_table(
        "agent_conversations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=True),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=False),
        sa.Column("answer_source", sa.String(), nullable=True),
        sa.Column("llm_provider", sa.String(), nullable=True),
        sa.Column("llm_model", sa.String(), nullable=True),
        sa.Column("llm_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_agent_conversations_id",
        "agent_conversations",
        ["id"],
        unique=False,
    )
    op.create_index(
        "ix_agent_conversations_job_id",
        "agent_conversations",
        ["job_id"],
        unique=False,
    )


def _validate_agent_conversations_table() -> None:
    _require_columns(
        "agent_conversations",
        {"id", "job_id", "question", "answer"},
    )
    _ensure_index(
        "agent_conversations",
        "ix_agent_conversations_id",
        ["id"],
        unique=False,
    )
    _ensure_index(
        "agent_conversations",
        "ix_agent_conversations_job_id",
        ["job_id"],
        unique=False,
    )


def _upgrade_jobs_table() -> None:
    if not _has_table("jobs"):
        _create_jobs_table()
        return

    _require_columns(
        "jobs",
        {
            "id",
            "input_path",
            "output_path",
            "blur_threshold",
            "status",
            "message",
            "created_at",
            "updated_at",
            "celery_task_id",
        },
    )

    existing_columns = _columns("jobs")
    has_user_fk = _has_foreign_key("jobs", ("user_id",), "users", ("id",))
    has_idempotency_unique = _has_unique_constraint(
        "jobs",
        "uq_jobs_user_id_idempotency_key",
        ("user_id", "idempotency_key"),
    )
    has_output_path_unique = _has_unique_constraint(
        "jobs",
        "uq_jobs_normalized_output_path",
        ("normalized_output_path",),
    )

    with op.batch_alter_table("jobs", recreate="always") as batch_op:
        if "user_id" not in existing_columns:
            batch_op.add_column(sa.Column("user_id", sa.Integer(), nullable=True))
        if "idempotency_key" not in existing_columns:
            batch_op.add_column(sa.Column("idempotency_key", sa.String(), nullable=True))
        if "input_fingerprint" not in existing_columns:
            batch_op.add_column(sa.Column("input_fingerprint", sa.String(), nullable=True))
        if "normalized_input_path" not in existing_columns:
            batch_op.add_column(sa.Column("normalized_input_path", sa.String(), nullable=True))
        if "normalized_output_path" not in existing_columns:
            batch_op.add_column(sa.Column("normalized_output_path", sa.String(), nullable=True))
        if "pipeline_version" not in existing_columns:
            batch_op.add_column(sa.Column("pipeline_version", sa.String(), nullable=True))
        if "batch_size" not in existing_columns:
            batch_op.add_column(sa.Column("batch_size", sa.Integer(), nullable=True))
        if "current_step" not in existing_columns:
            batch_op.add_column(sa.Column("current_step", sa.String(), nullable=True))
        if "total_batches" not in existing_columns:
            batch_op.add_column(sa.Column("total_batches", sa.Integer(), nullable=True))
        if "completed_batches" not in existing_columns:
            batch_op.add_column(sa.Column("completed_batches", sa.Integer(), nullable=True))
        if "attempt_count" not in existing_columns:
            batch_op.add_column(sa.Column("attempt_count", sa.Integer(), nullable=True))
        if "last_error" not in existing_columns:
            batch_op.add_column(sa.Column("last_error", sa.Text(), nullable=True))
        if "started_at" not in existing_columns:
            batch_op.add_column(sa.Column("started_at", sa.DateTime(), nullable=True))
        if "finished_at" not in existing_columns:
            batch_op.add_column(sa.Column("finished_at", sa.DateTime(), nullable=True))

        if not has_user_fk:
            batch_op.create_foreign_key(
                "fk_jobs_user_id_users",
                "users",
                ["user_id"],
                ["id"],
            )
        if not has_idempotency_unique:
            batch_op.create_unique_constraint(
                "uq_jobs_user_id_idempotency_key",
                ["user_id", "idempotency_key"],
            )
        if not has_output_path_unique:
            batch_op.create_unique_constraint(
                "uq_jobs_normalized_output_path",
                ["normalized_output_path"],
            )

    _ensure_index("jobs", "ix_jobs_user_id", ["user_id"], unique=False)
    _ensure_index(
        "jobs",
        "ix_jobs_normalized_output_path",
        ["normalized_output_path"],
        unique=False,
    )


def _create_job_batches_table_if_missing() -> None:
    if _has_table("job_batches"):
        _validate_job_batches_table()
        return

    op.create_table(
        "job_batches",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("job_id", sa.Integer(), nullable=False),
        sa.Column("step_name", sa.String(), nullable=False),
        sa.Column("batch_index", sa.Integer(), nullable=False),
        sa.Column("batch_key", sa.String(), nullable=False),
        sa.Column("input_hash", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=True),
        sa.Column("artifact_uri", sa.String(), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            name="fk_job_batches_job_id_jobs",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "job_id",
            "step_name",
            "batch_key",
            name="uq_job_batches_job_step_batch",
        ),
    )
    op.create_index("ix_job_batches_id", "job_batches", ["id"], unique=False)
    op.create_index("ix_job_batches_job_id", "job_batches", ["job_id"], unique=False)
    op.create_index("ix_job_batches_status", "job_batches", ["status"], unique=False)


def _validate_job_batches_table() -> None:
    _require_columns(
        "job_batches",
        {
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
        },
    )

    if not _has_foreign_key(
        "job_batches",
        ("job_id",),
        "jobs",
        ("id",),
    ):
        _fail_incomplete(
            "job_batches",
            "missing FOREIGN KEY(job_id) REFERENCES jobs(id)",
        )

    if not _has_unique_constraint(
        "job_batches",
        "uq_job_batches_job_step_batch",
        ("job_id", "step_name", "batch_key"),
    ):
        _fail_incomplete(
            "job_batches",
            "missing UNIQUE(job_id, step_name, batch_key)",
        )

    _ensure_index("job_batches", "ix_job_batches_id", ["id"], unique=False)
    _ensure_index("job_batches", "ix_job_batches_job_id", ["job_id"], unique=False)
    _ensure_index("job_batches", "ix_job_batches_status", ["status"], unique=False)


def upgrade() -> None:
    _create_users_table_if_missing()
    _upgrade_jobs_table()

    if not _has_table("agent_conversations"):
        _create_agent_conversations_table()
    else:
        _validate_agent_conversations_table()

    _create_job_batches_table_if_missing()


def downgrade() -> None:
    if _has_table("job_batches"):
        op.drop_table("job_batches")

    if not _has_table("jobs"):
        return

    existing_columns = _columns("jobs")
    existing_constraints = _unique_constraints("jobs")
    existing_foreign_keys = _foreign_keys("jobs")
    existing_indexes = _indexes("jobs")

    if "ix_jobs_normalized_output_path" in existing_indexes:
        op.drop_index("ix_jobs_normalized_output_path", table_name="jobs")
    if "ix_jobs_user_id" in existing_indexes:
        op.drop_index("ix_jobs_user_id", table_name="jobs")

    with op.batch_alter_table("jobs", recreate="always") as batch_op:
        if "uq_jobs_normalized_output_path" in existing_constraints:
            batch_op.drop_constraint(
                "uq_jobs_normalized_output_path",
                type_="unique",
            )
        if "uq_jobs_user_id_idempotency_key" in existing_constraints:
            batch_op.drop_constraint(
                "uq_jobs_user_id_idempotency_key",
                type_="unique",
            )
        if "fk_jobs_user_id_users" in existing_foreign_keys:
            batch_op.drop_constraint(
                "fk_jobs_user_id_users",
                type_="foreignkey",
            )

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
            if column_name in existing_columns:
                batch_op.drop_column(column_name)
