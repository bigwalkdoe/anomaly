# Execution & evidence gate — runner configuration dump

## Runner mode (production)

`apps/worker/src/anomaly_worker/main.py` sets the production default:
```
os.environ.setdefault("ANOMALY_RUNNER", "docker")
```
The executor (`anomaly_worker/executor.py`) resolves the runner at call time:
```
runner_mode = os.environ.get("ANOMALY_RUNNER", "fake").lower()
runner = DockerRunner() if runner_mode == "docker" else FakeRunner()
```
So in production the worker uses `DockerRunner` (isolated container path); inline runs are disabled.

`docker-compose.prod.yml` (anomaly-worker service):
```
ANOMALY_RUNNER: docker
ANOMALY_RUNNER_NETWORK: none
ANOMALY_INLINE_RUNS: "false"
```

## Network isolation

`DockerRunner._effective_network` resolves `spec.network` over `runner.network` and defaults to `"none"` when neither is set:
```
network = spec.network if spec.network is not None else self.network
return network if network is not None else "none"
```
The executor also defaults `ANOMALY_RUNNER_NETWORK` to `"none"` and audits any non-`none` override as `runner.network_override`.

Verified by `tests/core/test_runner_docker_path.py::test_runner_defaults_network_none` and `tests/core/test_runner_containment.py`.

## Containment hardening (Task 4)

- **Egress fail-closed:** `DockerRunner.run` refuses any non-`none` network without an allowlist (`exit_code=125`, stderr `Egress allowlist required for non-isolated network`) before a container starts. The allowlist is recorded on the container label `anomaly.egress_allowlist`; the executor reads `ANOMALY_RUNNER_EGRESS_ALLOWLIST` (comma-separated `host:port`).
- **Per-tool resource profiles:** `TOOL_RESOURCE_PROFILES` in `anomaly_core.runner` defines `mem_limit`, `pids_limit`, `cpu_quota`, and `cpu_period` for `nmap`, `masscan`, `nuclei`, `sqlmap`, `ffuf`, `httpx`, and `recon`. The executor imports this table and merges the tool profile into `RunSpec.resource_limits`.
- **Artifact quota:** `MAX_ARTIFACTS_PER_RUN = 100`, `cap_artifacts` enforces the cap, the container label `anomaly.max_artifacts` records it, and the executor truncates excess artifacts and emits `artifact.quota_exceeded`.
- **Runtime cancellation:** `RunSpec.cancel_event` (event-like `is_set()`) is polled by `_wait_for_container`; cancellation kills/removes the container and returns `exit_code=130` with `Execution cancelled` in stderr.

Verified by `tests/core/test_runner_containment.py` (fail-closed, labels, artifact cap, cancellation, profiles, executor wiring).

## Docker-unavailable failure path

When the Docker client is unavailable, `DockerRunner.run` returns `RunResult(exit_code=125, stderr="Docker client unavailable")` and the executor marks the run failed and audits `runner.execution_error`.

Verified by:
- `tests/core/test_runner_docker_path.py::test_docker_client_unavailable_returns_125`
- `tests/core/test_runner_docker_path.py::test_runner_125_audits_execution_error_and_fails_run`

## Scope / policy guardrails

Out-of-scope targets are denied before runner execution with `policy.denied` audit and no evidence created. Discovered out-of-scope targets are rejected with `scope.discovered_rejected` audit and not persisted.

Verified by:
- `tests/api/test_scope_policy_audit.py`
- `tests/core/test_executor_guardrails.py` (`test_out_of_scope_target_fails_before_runner_execution`, `test_discovered_targets_outside_scope_are_not_persisted`)
