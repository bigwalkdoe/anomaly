# Gap closure — complete governed execution

## Governing controls on execution entry points

Legacy runs (`routers/runs.py`), v1 runs (`routers/v1_slice.py`), and playbooks
(`routers/playbooks.py`) all use the shared `anomaly_api.assessment` flow:

- `load_engagement_with_scope` + `enforce_assessment_policy` before enqueue;
- `enqueue_assessment_run` / `enqueue_assessment_run_with_idempotency` creating an
  execution manifest and auditing allow/deny decisions;
- worker-side `execute_run` re-validates scope/policy and records denial audits before
  any runner invocation;
- schedule dispatch (`anomaly_core.scheduler.dispatch_due_schedules`) reuses the same
  policy/manifest/enqueue helpers;
- docstrings and code comments updated where approval state is enforced for engagement
  submission/approval and rejection flows.

## Hardened runner containment

Implemented in `packages/core/src/anomaly_core/runner.py` and wired through
`apps/worker/src/anomaly_worker/executor.py`:

- non-`none` runner networks fail closed (`exit_code=125`) unless an egress allowlist
  is configured; allowlist recorded on label `anomaly.egress_allowlist`;
- `ANOMALY_RUNNER_EGRESS_ALLOWLIST` read by executor and audited with the network
  override;
- per-tool resource profiles (`mem_limit`, `pids_limit`, `cpu_quota`, `cpu_period`)
  for all shipped tool wrappers plus `httpx`/`recon`;
- artifact quota `MAX_ARTIFACTS_PER_RUN = 100` enforced in runner/executor with
  label `anomaly.max_artifacts` and `artifact.quota_exceeded` audit;
- runtime cancellation hook (`RunSpec.cancel_event`) kills/removes the container and
  returns exit 130;
- worker production default `ANOMALY_RUNNER=docker`, compose worker sets
  `ANOMALY_RUNNER_NETWORK=none`, `ANOMALY_INLINE_RUNS=false`.

## Coverage and evidence

- `tests/core/test_runner_containment.py`
- `tests/core/test_runner.py`, `tests/core/test_runner_docker_path.py`
- `tests/core/test_executor_guardrails.py`
- `tests/api/test_scope_policy_audit.py`, `tests/api/test_idempotency_replay_e2e.py`
- `docs/specs/release-evidence/execution/runner-config.md`

Residual: the cancellation hook is a runtime runner API (`RunSpec.cancel_event`); there
is no persisted operator cancel endpoint yet. Owner: platform team; review: next release.
