from __future__ import annotations

import threading
import uuid
from typing import Any

import pytest
from anomaly_core.auth import hash_password
from anomaly_core.models import (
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
from anomaly_core.runner import (
    MAX_ARTIFACTS_PER_RUN,
    TOOL_RESOURCE_PROFILES,
    DockerRunner,
    FakeRunner,
    RunResult,
    RunSpec,
    cap_artifacts,
)
from anomaly_worker.executor import execute_run


class _FakeContainer:
    def __init__(self, *, status_code: int = 0, stdout: bytes = b"ok") -> None:
        self.status_code = status_code
        self._stdout = stdout
        self._stderr = b""
        self.killed = False
        self.removed = False

    def wait(self, timeout: int | None = None) -> dict[str, int]:
        return {"StatusCode": self.status_code}

    def logs(self, stdout: bool = True, stderr: bool = False) -> bytes:
        if stdout and not stderr:
            return self._stdout
        if stderr and not stdout:
            return self._stderr
        return self._stdout + self._stderr

    def kill(self) -> None:
        self.killed = True

    def remove(self, force: bool = True) -> None:
        self.removed = True


class _FakeContainers:
    def __init__(self, container: _FakeContainer) -> None:
        self._container = container
        self.last_kwargs: dict[str, Any] | None = None

    def run(self, **kwargs: Any) -> _FakeContainer:
        self.last_kwargs = kwargs
        return self._container


class _FakeDockerClient:
    def __init__(self, container: _FakeContainer) -> None:
        self.containers = _FakeContainers(container)


@pytest.mark.asyncio
async def test_non_isolated_network_without_egress_allowlist_fails_closed():
    container = _FakeContainer()
    client = _FakeDockerClient(container)
    runner = DockerRunner(client=client, network="anomaly-net")
    spec = RunSpec(tool="nmap", image="anomaly-tools-nmap:dev", network="anomaly-net")

    result = await runner.run(spec)

    assert result.exit_code == 125
    assert "egress allowlist" in result.stderr.lower()
    assert client.containers.last_kwargs is None, "containers must not start without policy"
    assert container.removed is False


@pytest.mark.asyncio
async def test_egress_allowlist_is_wired_as_network_policy_label():
    container = _FakeContainer()
    client = _FakeDockerClient(container)
    runner = DockerRunner(
        client=client,
        network="anomaly-net",
        egress_allowlist=["pypi.org:443", "github.com:443"],
    )
    spec = RunSpec(tool="nmap", image="anomaly-tools-nmap:dev", network="anomaly-net")

    result = await runner.run(spec)

    assert result.exit_code == 0
    assert client.containers.last_kwargs is not None
    kwargs = client.containers.last_kwargs
    assert kwargs["network"] == "anomaly-net"
    assert kwargs["labels"]["anomaly.egress_allowlist"] == "pypi.org:443,github.com:443"


def test_artifact_quota_is_capped_and_wired_into_spec():
    artifacts = [f"artifact-{i}" for i in range(MAX_ARTIFACTS_PER_RUN + 25)]
    assert cap_artifacts(artifacts) == artifacts[:MAX_ARTIFACTS_PER_RUN]
    assert cap_artifacts(["a", "b", "c"], max_artifacts=2) == ["a", "b"]
    assert cap_artifacts(["a", "b"], max_artifacts=0) == []

    runner = DockerRunner(client=object(), network="none")
    args = runner._build_args(RunSpec(tool="stub", image="x", max_artifacts=3))
    assert args["labels"]["anomaly.max_artifacts"] == "3"


@pytest.mark.asyncio
async def test_runtime_cancellation_kills_container_and_returns_130():
    cancel_event = threading.Event()

    class _CancellingContainer(_FakeContainer):
        def wait(self, timeout: int | None = None) -> dict[str, int]:
            cancel_event.set()
            raise TimeoutError("poll timeout")

    container = _CancellingContainer(status_code=0, stdout=b"partial")
    client = _FakeDockerClient(container)
    runner = DockerRunner(client=client, network="none")
    spec = RunSpec(
        tool="nmap",
        image="anomaly-tools-nmap:dev",
        timeout_s=5,
        cancel_event=cancel_event,
    )

    result = await runner.run(spec)

    assert result.exit_code == 130
    assert container.killed is True
    assert container.removed is True
    assert "cancelled" in result.stderr.lower()
    assert result.stdout == "partial"


def test_per_tool_profiles_are_richer_and_cover_all_tools():
    for tool in ("nmap", "masscan", "nuclei", "sqlmap", "ffuf", "httpx", "recon"):
        profile = TOOL_RESOURCE_PROFILES[tool]
        for key in ("mem_limit", "pids_limit", "cpu_quota", "cpu_period"):
            assert key in profile, f"{tool} profile missing {key}"
            assert profile[key], f"{tool} profile {key} must be truthy"

    assert TOOL_RESOURCE_PROFILES["nuclei"]["mem_limit"] == "768m"
    assert TOOL_RESOURCE_PROFILES["ffuf"]["pids_limit"] == 512
    assert "stub" not in TOOL_RESOURCE_PROFILES


async def _setup_run(db_session, *, tool: str = "nmap") -> Run:
    org = Organization(name="Containment Org", slug=f"containment-{uuid.uuid4().hex[:8]}")
    db_session.add(org)
    await db_session.flush()
    user = User(
        email=f"containment-{uuid.uuid4().hex[:8]}@example.com",
        name="Containment Tester",
        password_hash=hash_password("pw"),
    )
    db_session.add(user)
    await db_session.flush()
    engagement = Engagement(
        organization_id=org.id,
        name="Containment Engagement",
        mode=EngagementMode.own_infra,
        owner_id=user.id,
        status=EngagementStatus.approved,
    )
    db_session.add(engagement)
    await db_session.flush()
    scope = Scope(engagement_id=engagement.id)
    db_session.add(scope)
    await db_session.flush()
    db_session.add(ScopeEntry(scope_id=scope.id, kind="in", target_value="example.com"))
    run = Run(
        organization_id=org.id,
        engagement_id=engagement.id,
        user_id=user.id,
        tool=tool,
        target_ids=[],
        params={"targets": ["example.com"]},
        status=RunStatus.queued,
    )
    db_session.add(run)
    await db_session.commit()
    return run


@pytest.mark.asyncio
async def test_executor_applies_richer_tool_profile_to_run_spec(db_session):
    run = await _setup_run(db_session, tool="nmap")
    runner = FakeRunner(result=RunResult(exit_code=0, stdout="ok"))

    await execute_run(db_session, run.id, runner=runner)

    assert len(runner.specs) == 1
    limits = runner.specs[0].resource_limits
    profile = TOOL_RESOURCE_PROFILES["nmap"]
    assert limits["mem_limit"] == profile["mem_limit"]
    assert limits["pids_limit"] == profile["pids_limit"]
    assert limits["cpu_quota"] == profile["cpu_quota"]
    assert limits["cpu_period"] == profile["cpu_period"]


@pytest.mark.asyncio
async def test_executor_passes_egress_allowlist_and_artifact_quota(db_session, monkeypatch):
    monkeypatch.setenv("ANOMALY_RUNNER_NETWORK", "anomaly-net")
    monkeypatch.setenv(
        "ANOMALY_RUNNER_EGRESS_ALLOWLIST", "pypi.org:443, github.com:443"
    )
    run = await _setup_run(db_session, tool="nmap")
    runner = FakeRunner(result=RunResult(exit_code=0, stdout="ok"))

    await execute_run(db_session, run.id, runner=runner)

    spec = runner.specs[0]
    assert spec.network == "anomaly-net"
    assert spec.egress_allowlist == ["pypi.org:443", "github.com:443"]
    assert spec.max_artifacts == MAX_ARTIFACTS_PER_RUN
