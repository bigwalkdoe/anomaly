from __future__ import annotations

import uuid

import pytest
from anomaly_core.auth import hash_password
from anomaly_core.models import (
    AuditLog,
    Engagement,
    EngagementMode,
    EngagementStatus,
    Organization,
    Run,
    RunStatus,
    Scope,
    ScopeEntry,
    User,
)
from anomaly_core.runner import DockerRunner, RunResult, RunSpec
from anomaly_worker.executor import execute_run
from sqlalchemy import select


async def _setup_run(db_session, *, targets: list[str], scope_entries: list[str]):
    org = Organization(name="Docker Path Org", slug=f"docker-{uuid.uuid4().hex[:8]}")
    db_session.add(org)
    await db_session.flush()

    user = User(
        email=f"docker-{uuid.uuid4().hex[:8]}@example.com",
        name="Docker Tester",
        password_hash=hash_password("pw"),
    )
    db_session.add(user)
    await db_session.flush()

    engagement = Engagement(
        organization_id=org.id,
        name="Docker Path Engagement",
        mode=EngagementMode.own_infra,
        owner_id=user.id,
        status=EngagementStatus.approved,
    )
    db_session.add(engagement)
    await db_session.flush()

    scope = Scope(engagement_id=engagement.id)
    db_session.add(scope)
    await db_session.flush()
    for entry in scope_entries:
        db_session.add(ScopeEntry(scope_id=scope.id, kind="in", target_value=entry))

    run = Run(
        organization_id=org.id,
        engagement_id=engagement.id,
        user_id=user.id,
        tool="stub",
        target_ids=[],
        params={"targets": targets},
        status=RunStatus.queued,
    )
    db_session.add(run)
    await db_session.commit()
    return org, engagement, run


@pytest.mark.asyncio
async def test_docker_client_unavailable_returns_125(monkeypatch):
    """DockerRunner with no client must fail closed: exit 125, not a crash."""
    import docker

    monkeypatch.setattr(
        docker, "from_env", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no docker"))
    )
    runner = DockerRunner(client=None)
    assert runner.client is None
    result = await runner.run(
        RunSpec(
            tool="stub",
            image="anomaly-tools-stub:dev",
            target_values=["example.com"],
        )
    )
    assert result.exit_code == 125
    assert "Docker client unavailable" in result.stderr
    assert result.stdout == ""
    assert result.artifacts == []


@pytest.mark.asyncio
async def test_runner_125_audits_execution_error_and_fails_run(db_session):
    """An exit_code 125 run is marked failed and audited as runner.execution_error."""
    _org, _engagement, run = await _setup_run(
        db_session, targets=["example.com"], scope_entries=["example.com"]
    )

    class UnavailableRunner:
        async def run(self, spec):
            return RunResult(
                exit_code=125,
                stdout="",
                stderr="Docker client unavailable",
                artifacts=[],
            )

    result = await execute_run(db_session, run.id, runner=UnavailableRunner())

    assert result.status == RunStatus.failed
    audit = await db_session.scalar(
        select(AuditLog).where(
            AuditLog.action == "runner.execution_error",
            AuditLog.resource_id == run.id,
        )
    )
    assert audit is not None, "expected a runner.execution_error audit entry"
    assert audit.metadata["exit_code"] == 125


@pytest.mark.asyncio
async def test_runner_defaults_network_none():
    """DockerRunner defaults network isolation to 'none' when unspecified."""
    runner = DockerRunner(client=None)
    spec = RunSpec(
        tool="stub",
        image="anomaly-tools-stub:dev",
        target_values=["example.com"],
    )
    # network not set on spec or runner -> default "none"
    args = runner._build_args(spec)
    assert args["network"] == "none"
