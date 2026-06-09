from sqlalchemy import (
    Column,
    Integer,
    String,
    Float,
    DateTime,
    Text,
    Boolean,
    ForeignKey,
    UniqueConstraint,
)
from datetime import datetime

from backend.database import Base


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "idempotency_key",
            name="uq_jobs_user_id_idempotency_key",
        ),
        UniqueConstraint(
            "normalized_output_path",
            name="uq_jobs_normalized_output_path",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)

    user_id = Column(Integer, ForeignKey("users.id"), nullable=True, index=True)

    input_path = Column(String, nullable=False)
    output_path = Column(String, nullable=False)
    blur_threshold = Column(Float, default=100)

    idempotency_key = Column(String, nullable=True)
    input_fingerprint = Column(String, nullable=True)
    normalized_input_path = Column(String, nullable=True)
    normalized_output_path = Column(String, nullable=True, index=True)
    pipeline_version = Column(String, default="recovery-v0-stage1")
    batch_size = Column(Integer, default=50)

    status = Column(String, default="pending")
    message = Column(Text, default="")
    celery_task_id = Column(String, nullable=True)
    current_step = Column(String, default="created")
    total_batches = Column(Integer, default=0)
    completed_batches = Column(Integer, default=0)
    attempt_count = Column(Integer, default=0)
    last_error = Column(Text, nullable=True)

    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now)

    @property
    def job_id(self):
        return self.id


class JobBatch(Base):
    __tablename__ = "job_batches"
    __table_args__ = (
        UniqueConstraint(
            "job_id",
            "step_name",
            "batch_key",
            name="uq_job_batches_job_step_batch",
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    job_id = Column(Integer, ForeignKey("jobs.id"), nullable=False, index=True)
    step_name = Column(String, nullable=False)
    batch_index = Column(Integer, nullable=False)
    batch_key = Column(String, nullable=False)
    input_hash = Column(String, nullable=False)
    status = Column(String, default="pending", index=True)
    artifact_uri = Column(String, nullable=True)
    attempt_count = Column(Integer, default=0)
    last_error = Column(Text, nullable=True)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.now)
    updated_at = Column(DateTime, default=datetime.now)


class AgentConversation(Base):
    __tablename__ = "agent_conversations"

    id = Column(Integer, primary_key=True, index=True)

    job_id = Column(Integer, index=True)

    question = Column(Text, nullable=False)
    answer = Column(Text, nullable=False)

    answer_source = Column(String, default="rule_based")
    llm_provider = Column(String, nullable=True)
    llm_model = Column(String, nullable=True)
    llm_error = Column(Text, nullable=True)

    created_at = Column(DateTime, default=datetime.now)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)

    username = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False)

    is_active = Column(Boolean, default=True)

    created_at = Column(DateTime, default=datetime.now)
