from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import threading

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.models import AgentConversation, Job, JobBatch, User


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def register_and_login(client, username, password="test123456"):
    register_response = client.post(
        "/api/v1/auth/register",
        json={
            "username": username,
            "password": password,
        },
    )
    assert register_response.status_code == 200

    login_response = client.post(
        "/api/v1/auth/login",
        data={
            "username": username,
            "password": password,
        },
    )
    assert login_response.status_code == 200

    return {
        "Authorization": f"Bearer {login_response.json()['access_token']}"
    }


def create_job(client, headers, output_path, input_path="dataset/images"):
    response = client.post(
        "/api/v1/jobs/",
        headers=headers,
        json={
            "input_path": input_path,
            "output_path": output_path,
            "auto_run": False,
        },
    )
    assert response.status_code == 200
    return response.json()["id"]


def enable_fake_celery(monkeypatch):
    import backend.routers.jobs as jobs_router

    calls = []
    lock = threading.Lock()

    class FakeTask:
        def delay(self, *args):
            with lock:
                calls.append(args)
                task_number = len(calls)

            class Result:
                id = f"fake-task-{task_number}"

            return Result()

    monkeypatch.setattr(jobs_router, "TASK_QUEUE_MODE", "celery")
    monkeypatch.setattr(jobs_router, "run_pipeline_task", FakeTask())

    return calls


def install_output_conflict_barrier(monkeypatch, parties=2):
    import backend.routers.jobs as jobs_router

    original = jobs_router.raise_if_output_path_conflicts
    barrier = threading.Barrier(parties)

    def wrapped_raise_if_output_path_conflicts(*args, **kwargs):
        result = original(*args, **kwargs)
        try:
            barrier.wait(timeout=5)
        except threading.BrokenBarrierError:
            pass
        return result

    monkeypatch.setattr(
        jobs_router,
        "raise_if_output_path_conflicts",
        wrapped_raise_if_output_path_conflicts,
    )


def sha256_file(path: Path):
    if not path.exists():
        return None

    digest = hashlib.sha256()
    with path.open("rb") as file_obj:
        for chunk in iter(lambda: file_obj.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def test_importing_main_does_not_touch_production_database(
    tmp_path,
    real_database_path,
):
    before_hash = sha256_file(real_database_path)
    import_db_path = tmp_path / "import_main_check.db"
    env = os.environ.copy()
    env["DATABASE_URL"] = f"sqlite:///{import_db_path}"
    env["PYTHONPATH"] = (
        str(PROJECT_ROOT)
        + os.pathsep
        + env.get("PYTHONPATH", "")
    )

    code = """
from sqlalchemy.schema import MetaData

def fail_create_all(*args, **kwargs):
    raise AssertionError("backend.main must not create tables on import")

MetaData.create_all = fail_create_all
import backend.main
"""

    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=PROJECT_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert sha256_file(real_database_path) == before_hash


def test_global_sessionlocal_uses_test_database(test_database_path):
    import backend.database as database
    import backend.services.pipeline_service as pipeline_service
    import backend.tools.common as tools_common

    expected_path = test_database_path.resolve()

    assert Path(database.engine.url.database).resolve() == expected_path
    assert Path(database.SessionLocal.kw["bind"].url.database).resolve() == expected_path
    assert Path(pipeline_service.SessionLocal.kw["bind"].url.database).resolve() == expected_path
    assert Path(tools_common.SessionLocal.kw["bind"].url.database).resolve() == expected_path


def test_test_database_operations_do_not_change_real_database(
    client,
    auth_headers,
    real_database_path,
):
    before_hash = sha256_file(real_database_path)

    response = client.get("/api/v1/jobs/", headers=auth_headers)

    assert response.status_code == 200
    assert sha256_file(real_database_path) == before_hash


def test_sqlite_foreign_keys_are_enabled(db_engine):
    with db_engine.connect() as connection:
        enabled = connection.execute(text("PRAGMA foreign_keys")).scalar_one()

    assert enabled == 1


def test_job_invalid_user_fk_fails(db_engine):
    with Session(db_engine) as db:
        db.add(
            Job(
                user_id=9999,
                input_path="dataset/images",
                output_path="output/invalid_user_fk",
                blur_threshold=50,
                normalized_output_path="output/invalid_user_fk",
            )
        )

        with pytest.raises(IntegrityError):
            db.commit()


def test_job_batch_invalid_job_fk_fails(db_engine):
    with Session(db_engine) as db:
        db.add(
            JobBatch(
                job_id=9999,
                step_name="image_quality",
                batch_index=0,
                batch_key="batch-0",
                input_hash="hash",
            )
        )

        with pytest.raises(IntegrityError):
            db.commit()


def test_runtime_schema_contains_foreign_keys(db_engine):
    inspector = inspect(db_engine)
    jobs_fks = inspector.get_foreign_keys("jobs")
    batch_fks = inspector.get_foreign_keys("job_batches")

    assert any(
        fk.get("constrained_columns") == ["user_id"]
        and fk.get("referred_table") == "users"
        and fk.get("referred_columns") == ["id"]
        for fk in jobs_fks
    )
    assert any(
        fk.get("constrained_columns") == ["job_id"]
        and fk.get("referred_table") == "jobs"
        and fk.get("referred_columns") == ["id"]
        for fk in batch_fks
    )


def test_create_auto_run_job_requires_idempotency_key(client, auth_headers, monkeypatch):
    calls = enable_fake_celery(monkeypatch)

    response = client.post(
        "/api/v1/jobs/",
        headers=auth_headers,
        json={
            "input_path": "dataset/images",
            "output_path": "output/requires_key",
            "auto_run": True,
        },
    )

    assert response.status_code == 400
    assert calls == []


def test_same_user_same_key_same_fingerprint_returns_existing_job(
    client,
    auth_headers,
    monkeypatch,
):
    calls = enable_fake_celery(monkeypatch)
    headers = {
        **auth_headers,
        "Idempotency-Key": "same-key",
    }
    payload = {
        "input_path": "dataset/images",
        "output_path": "output/same_key",
        "blur_threshold": 50,
        "auto_run": True,
    }

    response_1 = client.post("/api/v1/jobs/", headers=headers, json=payload)
    response_2 = client.post("/api/v1/jobs/", headers=headers, json=payload)

    assert response_1.status_code == 200
    assert response_2.status_code == 200
    assert response_1.json()["id"] == response_2.json()["id"]
    assert len(calls) == 1


def test_same_user_same_key_different_fingerprint_returns_409(
    client,
    auth_headers,
    monkeypatch,
):
    enable_fake_celery(monkeypatch)
    headers = {
        **auth_headers,
        "Idempotency-Key": "reused-key",
    }

    response_1 = client.post(
        "/api/v1/jobs/",
        headers=headers,
        json={
            "input_path": "dataset/images",
            "output_path": "output/reused_key",
            "blur_threshold": 50,
            "auto_run": True,
        },
    )
    response_2 = client.post(
        "/api/v1/jobs/",
        headers=headers,
        json={
            "input_path": "dataset/images",
            "output_path": "output/reused_key",
            "blur_threshold": 75,
            "auto_run": True,
        },
    )

    assert response_1.status_code == 200
    assert response_2.status_code == 409


def test_different_users_can_reuse_same_idempotency_key(client, monkeypatch):
    calls = enable_fake_celery(monkeypatch)
    headers_1 = register_and_login(client, "alice")
    headers_2 = register_and_login(client, "bob")
    key = "shared-key"

    response_1 = client.post(
        "/api/v1/jobs/",
        headers={**headers_1, "Idempotency-Key": key},
        json={
            "input_path": "dataset/images",
            "output_path": "output/alice_shared",
            "auto_run": True,
        },
    )
    response_2 = client.post(
        "/api/v1/jobs/",
        headers={**headers_2, "Idempotency-Key": key},
        json={
            "input_path": "dataset/images",
            "output_path": "output/bob_shared",
            "auto_run": True,
        },
    )

    assert response_1.status_code == 200
    assert response_2.status_code == 200
    assert response_1.json()["id"] != response_2.json()["id"]
    assert len(calls) == 2


def test_same_output_path_different_job_returns_409(client, auth_headers):
    payload = {
        "input_path": "dataset/images",
        "output_path": "output/output_conflict",
        "auto_run": False,
    }

    response_1 = client.post("/api/v1/jobs/", headers=auth_headers, json=payload)
    response_2 = client.post("/api/v1/jobs/", headers=auth_headers, json=payload)

    assert response_1.status_code == 200
    assert response_2.status_code == 409


def test_concurrent_duplicate_submission_creates_one_job(
    client_factory,
    auth_headers,
    monkeypatch,
):
    enable_fake_celery(monkeypatch)
    install_output_conflict_barrier(monkeypatch)
    headers = {
        **auth_headers,
        "Idempotency-Key": "concurrent-key",
    }
    payload = {
        "input_path": "dataset/images",
        "output_path": "output/concurrent_key",
        "auto_run": True,
    }

    with client_factory() as client_1, client_factory() as client_2:
        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(
                executor.map(
                    lambda test_client: test_client.post(
                        "/api/v1/jobs/",
                        headers=headers,
                        json=payload,
                    ),
                    [client_1, client_2],
                )
            )

        assert all(response.status_code == 200 for response in responses)
        assert responses[0].json()["id"] == responses[1].json()["id"]

        list_response = client_1.get("/api/v1/jobs/", headers=auth_headers)
        assert list_response.status_code == 200
        assert len(list_response.json()) == 1


def test_concurrent_duplicate_submission_dispatches_once(
    client_factory,
    auth_headers,
    monkeypatch,
):
    calls = enable_fake_celery(monkeypatch)
    install_output_conflict_barrier(monkeypatch)
    headers = {
        **auth_headers,
        "Idempotency-Key": "concurrent-dispatch-key",
    }
    payload = {
        "input_path": "dataset/images",
        "output_path": "output/concurrent_dispatch_key",
        "auto_run": True,
    }

    with client_factory() as client_1, client_factory() as client_2:
        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(
                executor.map(
                    lambda test_client: test_client.post(
                        "/api/v1/jobs/",
                        headers=headers,
                        json=payload,
                    ),
                    [client_1, client_2],
                )
            )

    assert all(response.status_code == 200 for response in responses)
    assert len(calls) == 1


def test_concurrent_output_path_conflict_returns_409(
    client_factory,
    auth_headers,
    monkeypatch,
):
    calls = enable_fake_celery(monkeypatch)
    install_output_conflict_barrier(monkeypatch)
    output_path = "output/concurrent_output_conflict"
    payload = {
        "input_path": "dataset/images",
        "output_path": output_path,
        "auto_run": True,
    }

    with client_factory() as client_1, client_factory() as client_2:
        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(
                executor.map(
                    lambda request_data: request_data[0].post(
                        "/api/v1/jobs/",
                        headers={
                            **auth_headers,
                            "Idempotency-Key": request_data[1],
                        },
                        json=payload,
                    ),
                    [(client_1, "output-conflict-a"), (client_2, "output-conflict-b")],
                )
            )

        statuses = sorted(response.status_code for response in responses)
        assert statuses == [200, 409]
        assert len(calls) == 1

        list_response = client_1.get("/api/v1/jobs/", headers=auth_headers)
        assert list_response.status_code == 200
        assert len(list_response.json()) == 1


def test_job_is_bound_to_current_user(client, auth_headers, db_engine):
    response = client.post(
        "/api/v1/jobs/",
        headers=auth_headers,
        json={
            "input_path": "dataset/images",
            "output_path": "output/bound_user",
            "auto_run": False,
        },
    )

    assert response.status_code == 200

    with Session(db_engine) as db:
        job = db.query(Job).filter(Job.id == response.json()["id"]).first()
        assert job is not None
        assert job.user_id is not None


def test_user_cannot_list_another_users_job(client):
    headers_1 = register_and_login(client, "owner")
    headers_2 = register_and_login(client, "reader")

    create_job(client, headers_1, "output/private_job")

    list_response = client.get("/api/v1/jobs/", headers=headers_2)
    assert list_response.status_code == 200
    assert list_response.json() == []


def test_user_cannot_read_another_users_job(client):
    headers_1 = register_and_login(client, "read-owner")
    headers_2 = register_and_login(client, "read-other")
    job_id = create_job(client, headers_1, "output/read_private")

    response = client.get(f"/api/v1/jobs/{job_id}", headers=headers_2)
    assert response.status_code == 404


def test_user_cannot_read_another_users_log(client):
    headers_1 = register_and_login(client, "log-owner")
    headers_2 = register_and_login(client, "log-other")
    job_id = create_job(client, headers_1, "output/log_private")

    response = client.get(f"/api/v1/jobs/{job_id}/log", headers=headers_2)
    assert response.status_code == 404


def test_user_cannot_read_another_users_report(client):
    headers_1 = register_and_login(client, "report-owner")
    headers_2 = register_and_login(client, "report-other")
    job_id = create_job(client, headers_1, "output/report_private")

    response = client.get(f"/api/v1/jobs/{job_id}/report", headers=headers_2)
    assert response.status_code == 404


def test_user_cannot_trigger_after_colmap_for_another_users_job(client):
    headers_1 = register_and_login(client, "after-owner")
    headers_2 = register_and_login(client, "after-other")
    job_id = create_job(client, headers_1, "output/after_private")

    response = client.post(f"/api/v1/jobs/{job_id}/after-colmap", headers=headers_2)
    assert response.status_code == 404


def test_user_cannot_diagnose_another_users_job(client):
    headers_1 = register_and_login(client, "diagnose-owner")
    headers_2 = register_and_login(client, "diagnose-other")
    job_id = create_job(client, headers_1, "output/diagnose_private")

    response = client.post(
        "/api/v1/agent/diagnose",
        headers=headers_2,
        json={"job_id": job_id},
    )

    assert response.status_code == 404


def test_user_cannot_chat_with_another_users_job(client):
    headers_1 = register_and_login(client, "chat-owner")
    headers_2 = register_and_login(client, "chat-other")
    job_id = create_job(client, headers_1, "output/chat_private")

    response = client.post(
        "/api/v1/agent/chat",
        headers=headers_2,
        json={"job_id": job_id, "question": "status?"},
    )

    assert response.status_code == 404


def test_user_cannot_read_another_users_conversations(client):
    headers_1 = register_and_login(client, "conversation-owner")
    headers_2 = register_and_login(client, "conversation-other")
    job_id = create_job(client, headers_1, "output/conversation_private")

    response = client.get(
        f"/api/v1/agent/jobs/{job_id}/conversations",
        headers=headers_2,
    )

    assert response.status_code == 404


def test_user_cannot_read_another_users_context_preview(client):
    headers_1 = register_and_login(client, "context-owner")
    headers_2 = register_and_login(client, "context-other")
    job_id = create_job(client, headers_1, "output/context_private")

    response = client.get(
        f"/api/v1/agent/jobs/{job_id}/context-preview",
        headers=headers_2,
    )

    assert response.status_code == 404


def test_user_cannot_read_another_users_retrieval_preview(client):
    headers_1 = register_and_login(client, "retrieval-owner")
    headers_2 = register_and_login(client, "retrieval-other")
    job_id = create_job(client, headers_1, "output/retrieval_private")

    response = client.get(
        f"/api/v1/agent/jobs/{job_id}/retrieval-preview",
        headers=headers_2,
        params={"question": "status?"},
    )

    assert response.status_code == 404


def test_user_cannot_read_another_users_graph_debug(client):
    headers_1 = register_and_login(client, "graph-owner")
    headers_2 = register_and_login(client, "graph-other")
    job_id = create_job(client, headers_1, "output/graph_private")

    response = client.post(
        "/api/v1/agent/graph-debug",
        headers=headers_2,
        json={"job_id": job_id, "question": "status?"},
    )

    assert response.status_code == 404


def test_agent_routes_do_not_expose_legacy_null_owner_job(
    client,
    auth_headers,
    db_engine,
):
    with Session(db_engine) as db:
        job = Job(
            user_id=None,
            input_path="dataset/images",
            output_path="output/legacy_null_agent",
            blur_threshold=50,
            status="registered",
            normalized_output_path="output/legacy_null_agent",
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        job_id = job.id

        db.add(
            AgentConversation(
                job_id=job_id,
                question="q",
                answer="a",
            )
        )
        db.commit()

    checks = [
        client.post(
            "/api/v1/agent/diagnose",
            headers=auth_headers,
            json={"job_id": job_id},
        ),
        client.post(
            "/api/v1/agent/chat",
            headers=auth_headers,
            json={"job_id": job_id, "question": "status?"},
        ),
        client.get(
            f"/api/v1/agent/jobs/{job_id}/conversations",
            headers=auth_headers,
        ),
        client.get(
            f"/api/v1/agent/jobs/{job_id}/context-preview",
            headers=auth_headers,
        ),
        client.get(
            f"/api/v1/agent/jobs/{job_id}/retrieval-preview",
            headers=auth_headers,
            params={"question": "status?"},
        ),
        client.post(
            "/api/v1/agent/graph-debug",
            headers=auth_headers,
            json={"job_id": job_id, "question": "status?"},
        ),
    ]

    assert all(response.status_code == 404 for response in checks)


def test_mcp_disabled_by_default(monkeypatch):
    monkeypatch.setenv("ENABLE_TRUSTED_INTERNAL_MCP", "false")

    import backend.mcp_server as mcp_server

    result = mcp_server.get_job_status(1)

    assert result["error"] == "Trusted internal MCP is disabled."
    with pytest.raises(RuntimeError):
        mcp_server.main()


def test_mcp_trusted_internal_mode_allows_supported_tool(monkeypatch, db_engine):
    monkeypatch.setenv("ENABLE_TRUSTED_INTERNAL_MCP", "true")

    with Session(db_engine) as db:
        user = User(
            username="mcp-user",
            hashed_password="hash",
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        job = Job(
            user_id=user.id,
            input_path="dataset/images",
            output_path="output/mcp_allowed",
            blur_threshold=50,
            status="registered",
            normalized_output_path="output/mcp_allowed",
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        job_id = job.id

    import backend.mcp_server as mcp_server

    result = mcp_server.get_job_status(job_id)

    assert result["id"] == job_id
    assert result["status"] == "registered"


def test_mcp_rejects_legacy_null_owner_job(monkeypatch, db_engine):
    monkeypatch.setenv("ENABLE_TRUSTED_INTERNAL_MCP", "true")

    with Session(db_engine) as db:
        job = Job(
            user_id=None,
            input_path="dataset/images",
            output_path="output/mcp_legacy_null",
            blur_threshold=50,
            status="registered",
            normalized_output_path="output/mcp_legacy_null",
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        job_id = job.id

    import backend.mcp_server as mcp_server

    result = mcp_server.get_job_status(job_id)

    assert result["error"] == "Legacy unowned jobs are not available through MCP."


def test_status_response_contains_recovery_fields(client, auth_headers):
    job_id = create_job(client, auth_headers, "output/status_fields")

    response = client.get(f"/api/v1/jobs/{job_id}", headers=auth_headers)

    assert response.status_code == 200
    data = response.json()
    assert data["job_id"] == job_id
    for field in [
        "current_step",
        "total_batches",
        "completed_batches",
        "attempt_count",
        "last_error",
        "started_at",
        "finished_at",
        "created_at",
        "updated_at",
    ]:
        assert field in data
