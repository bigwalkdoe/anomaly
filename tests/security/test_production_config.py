from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def test_production_compose_has_no_insecure_defaults():
    compose = _read("docker-compose.prod.yml")

    for required in (
        "${POSTGRES_PASSWORD:?Set POSTGRES_PASSWORD}",
        "${REDIS_PASSWORD:?Set REDIS_PASSWORD}",
        "${MINIO_ROOT_USER:?Set MINIO_ROOT_USER}",
        "${MINIO_ROOT_PASSWORD:?Set MINIO_ROOT_PASSWORD}",
        "${JWT_SECRET:?Set JWT_SECRET}",
        "${ANOMALY_CORS_ORIGINS:?Set ANOMALY_CORS_ORIGINS}",
    ):
        assert required in compose, required

    assert ":-minioadmin}" not in compose
    assert "      CORS_ORIGINS:" not in compose
    assert 'ANOMALY_METRICS_AUTH_REQUIRED: "true"' in compose
    assert "ANOMALY_RUNNER: docker" in compose
    assert "ANOMALY_RUNNER_NETWORK: none" in compose
    assert 'ANOMALY_INLINE_RUNS: "false"' in compose
    assert "      RUNNER_NETWORK:" not in compose


def test_env_example_has_no_insecure_secret_defaults():
    env_example = _read(".env.example")

    assert "=minioadmin" not in env_example
    assert "=dev-only" not in env_example
    assert "JWT_SECRET=CHANGE_ME" in env_example
    assert "MINIO_ACCESS_KEY=CHANGE_ME" in env_example
    assert "MINIO_SECRET_KEY=CHANGE_ME" in env_example
    assert "ANOMALY_RUNNER_NETWORK=none" in env_example
    assert "ANOMALY_CORS_ORIGINS=" in env_example


def test_helm_values_do_not_hardcode_default_secrets():
    helm = _read("deploy/helm/anomaly/values.yaml")

    assert '"minioadmin"' not in helm
    assert "CHANGE_ME" in helm
    assert "ANOMALY_RUNNER_NETWORK" in helm
