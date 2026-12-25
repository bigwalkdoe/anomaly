from __future__ import annotations

import asyncio
import contextlib
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

MAX_RUNNER_OUTPUT_BYTES = 1024 * 1024
MAX_ARTIFACTS_PER_RUN = 100

# Richer per-tool resource profiles merged into each RunSpec by the executor.
TOOL_RESOURCE_PROFILES: dict[str, dict[str, Any]] = {
    "nmap": {
        "mem_limit": "512m",
        "pids_limit": 256,
        "cpu_quota": 100000,
        "cpu_period": 100000,
    },
    "masscan": {
        "mem_limit": "512m",
        "pids_limit": 256,
        "cpu_quota": 100000,
        "cpu_period": 100000,
    },
    "nuclei": {
        "mem_limit": "768m",
        "pids_limit": 512,
        "cpu_quota": 100000,
        "cpu_period": 100000,
    },
    "sqlmap": {
        "mem_limit": "512m",
        "pids_limit": 256,
        "cpu_quota": 100000,
        "cpu_period": 100000,
    },
    "ffuf": {
        "mem_limit": "512m",
        "pids_limit": 512,
        "cpu_quota": 100000,
        "cpu_period": 100000,
    },
    "httpx": {
        "mem_limit": "512m",
        "pids_limit": 256,
        "cpu_quota": 100000,
        "cpu_period": 100000,
    },
    "recon": {
        "mem_limit": "512m",
        "pids_limit": 256,
        "cpu_quota": 100000,
        "cpu_period": 100000,
    },
}


@dataclass
class RunSpec:
    tool: str
    image: str
    target_values: list[str] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)
    env: dict[str, str] = field(default_factory=dict)
    timeout_s: int = 300
    network: str | None = None
    resource_limits: dict[str, Any] = field(default_factory=dict)
    command: list[str] | None = None
    egress_allowlist: list[str] = field(default_factory=list)
    max_artifacts: int = MAX_ARTIFACTS_PER_RUN
    cancel_event: Any = None


@dataclass
class RunResult:
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    artifacts: list[str] = field(default_factory=list)
    duration_s: float = 0.0


class RunnerBackend(Protocol):
    async def run(self, spec: RunSpec) -> RunResult:  # pragma: no cover - protocol
        ...


class FakeRunner:
    def __init__(self, result: RunResult | None = None) -> None:
        self.specs: list[RunSpec] = []
        self.result = result or RunResult(exit_code=0, stdout="", stderr="")

    async def run(self, spec: RunSpec) -> RunResult:
        self.specs.append(spec)
        return self.result


def cap_artifacts(
    artifacts: list[str], max_artifacts: int = MAX_ARTIFACTS_PER_RUN
) -> list[str]:
    """Enforce the per-run artifact quota."""
    limit = max(0, int(max_artifacts))
    return list(artifacts)[:limit]


class _RunCancelled(Exception):
    """Internal signal that the runtime cancellation hook fired."""


def _wait_for_container(container: Any, timeout_s: int, cancel_event: Any) -> Any:
    """Wait for a container, enforcing a timeout and optional runtime cancellation.

    When ``cancel_event`` is provided, the wait is sliced so cancellation is observed
    promptly. Without a cancel event the original single wait call is used.
    """
    timeout_s = max(1, int(timeout_s))
    if cancel_event is None:
        return container.wait(timeout=timeout_s)

    deadline = time.monotonic() + timeout_s
    while True:
        if cancel_event.is_set():
            raise _RunCancelled()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Execution timed out")
        try:
            return container.wait(timeout=min(0.5, max(0.05, remaining)))
        except Exception:
            if cancel_event.is_set():
                raise _RunCancelled() from None
            if time.monotonic() >= deadline:
                raise
            continue


class DockerRunner:
    def __init__(
        self,
        client: Any = None,
        network: str | None = None,
        egress_allowlist: list[str] | None = None,
    ) -> None:
        try:
            import docker  # type: ignore

            self.client = client or docker.from_env()
        except Exception:
            self.client = client
        self.network = network
        self.egress_allowlist = list(egress_allowlist or [])

    def _effective_network(self, spec: RunSpec) -> str:
        network = spec.network if spec.network is not None else self.network
        return network if network is not None else "none"

    def _effective_egress_allowlist(self, spec: RunSpec) -> list[str]:
        if spec.egress_allowlist:
            return list(spec.egress_allowlist)
        return list(self.egress_allowlist)

    async def run(self, spec: RunSpec) -> RunResult:
        network = self._effective_network(spec)
        allowlist = self._effective_egress_allowlist(spec)
        # Fail closed: any non-isolated network requires an explicit egress allow-list.
        if network != "none" and not allowlist:
            return RunResult(
                exit_code=125,
                stdout="",
                stderr="Egress allowlist required for non-isolated network",
                artifacts=[],
                duration_s=0.0,
            )
        args = self._build_args(spec)
        if self.client is None:
            return RunResult(
                exit_code=125,
                stdout="",
                stderr="Docker client unavailable",
                artifacts=[],
                duration_s=0.0,
            )

        def _run_sync() -> RunResult:
            def _cap(b: bytes) -> str:
                if len(b) > MAX_RUNNER_OUTPUT_BYTES:
                    b = b[:MAX_RUNNER_OUTPUT_BYTES]
                    return b.decode("utf-8", errors="replace") + "\n[output truncated]"
                return b.decode("utf-8", errors="replace")

            started = time.monotonic()
            container = None
            try:
                container = self.client.containers.run(detach=True, **args)
                try:
                    wait_result = _wait_for_container(
                        container, spec.timeout_s, spec.cancel_event
                    )
                except _RunCancelled:
                    with contextlib.suppress(Exception):
                        container.kill()
                    with contextlib.suppress(Exception):
                        container.wait(timeout=5)
                    duration = time.monotonic() - started
                    stdout = b""
                    stderr = b""
                    with contextlib.suppress(Exception):
                        stdout = container.logs(stdout=True, stderr=False) or b""
                        stderr = container.logs(stdout=False, stderr=True) or b""
                    return RunResult(
                        exit_code=130,
                        stdout=_cap(stdout),
                        stderr=(_cap(stderr) + "\nExecution cancelled").strip(),
                        artifacts=[],
                        duration_s=duration,
                    )
                except Exception:
                    with contextlib.suppress(Exception):
                        container.kill()
                    with contextlib.suppress(Exception):
                        container.wait(timeout=5)
                    duration = time.monotonic() - started
                    stdout = b""
                    stderr = b""
                    with contextlib.suppress(Exception):
                        stdout = container.logs(stdout=True, stderr=False) or b""
                        stderr = container.logs(stdout=False, stderr=True) or b""
                    timeout_msg = "\nExecution timed out"
                    return RunResult(
                        exit_code=124,
                        stdout=_cap(stdout),
                        stderr=(_cap(stderr) + timeout_msg).strip(),
                        artifacts=[],
                        duration_s=duration,
                    )

                status_code = 1
                if isinstance(wait_result, dict):
                    status_code = int(wait_result.get("StatusCode", 1))
                else:
                    try:
                        status_code = int(wait_result)
                    except Exception:
                        status_code = 1
                stdout, stderr = b"", b""
                with contextlib.suppress(Exception):
                    stdout = container.logs(stdout=True, stderr=False) or b""
                    stderr = container.logs(stdout=False, stderr=True) or b""
                duration = time.monotonic() - started
                return RunResult(
                    exit_code=status_code,
                    stdout=_cap(stdout),
                    stderr=_cap(stderr),
                    artifacts=cap_artifacts([], spec.max_artifacts),
                    duration_s=duration,
                )
            except Exception as exc:
                duration = time.monotonic() - started
                return RunResult(
                    exit_code=125,
                    stdout="",
                    stderr=str(exc),
                    artifacts=[],
                    duration_s=duration,
                )
            finally:
                if container is not None:
                    with contextlib.suppress(Exception):
                        container.remove(force=True)

        return await asyncio.to_thread(_run_sync)

    def _build_args(self, spec: RunSpec) -> dict[str, Any]:
        limits = spec.resource_limits or {}
        network = self._effective_network(spec)
        allowlist = self._effective_egress_allowlist(spec)
        labels: dict[str, str] = {}
        if allowlist:
            labels["anomaly.egress_allowlist"] = ",".join(allowlist)
        labels["anomaly.max_artifacts"] = str(max(0, int(spec.max_artifacts)))
        args: dict[str, Any] = {
            "image": spec.image,
            "command": spec.command,
            "network": network,
            "environment": spec.env or None,
            "labels": labels,
            "mem_limit": limits.get("mem_limit"),
            "cpu_period": limits.get("cpu_period"),
            "cpu_quota": limits.get("cpu_quota"),
            "pids_limit": limits.get("pids_limit", 256),
            "privileged": False,
            "read_only": True,
            "cap_drop": ["ALL"],
            "security_opt": ["no-new-privileges:true"],
            "tmpfs": {"/tmp": "rw,noexec,nosuid,size=64m"},  # nosec B108 - scoped tmpfs
        }
        if limits.get("nano_cpus") is not None:
            args["nano_cpus"] = limits.get("nano_cpus")
        return args
