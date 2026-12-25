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

`DockerRunner._build_args` defaults `network` to `"none"` when neither `spec.network` nor `runner.network` is set:
```
network = spec.network if spec.network is not None else self.network
if network is None:
    network = "none"
```
The executor also defaults `ANOMALY_RUNNER_NETWORK` to `"none"` and audits any non-`none` override as `runner.network_override`.

Verified by `tests/core/test_runner_docker_path.py::test_runner_defaults_network_none`.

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
