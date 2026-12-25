from __future__ import annotations

import importlib
import os

import anomaly_api.main as main_module
import pytest

_ORIGINAL_ENV = {
    "ANOMALY_CORS_ORIGINS": os.environ.get("ANOMALY_CORS_ORIGINS"),
    "CORS_ALLOW_ORIGINS": os.environ.get("CORS_ALLOW_ORIGINS"),
}


def _allow_origins_for(env_origins: str | None) -> list[str]:
    """Build a fresh app with controlled CORS env and return its CORS allow_origins."""
    if env_origins is None:
        os.environ.pop("ANOMALY_CORS_ORIGINS", None)
        os.environ.pop("CORS_ALLOW_ORIGINS", None)
    else:
        os.environ["ANOMALY_CORS_ORIGINS"] = env_origins
    importlib.reload(main_module)
    app = main_module.app
    for mw in app.user_middleware:
        if mw.cls.__name__ == "CORSMiddleware":
            return list(mw.kwargs.get("allow_origins") or [])
    raise AssertionError("CORSMiddleware not found on app")


@pytest.fixture(autouse=True)
def _restore_app():
    yield
    # Restore env and rebuild the original app so other test files are unaffected.
    for k, v in _ORIGINAL_ENV.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    importlib.reload(main_module)


def test_cors_default_is_not_wildcard():
    """Production must not fall back to allowing all origins."""
    allow_origins = _allow_origins_for(None)
    assert "*" not in allow_origins, f"CORS must fail closed, got {allow_origins}"


def test_cors_explicit_origins_preserved():
    allow_origins = _allow_origins_for(
        "https://app.example.com,https://admin.example.com"
    )
    assert allow_origins == ["https://app.example.com", "https://admin.example.com"]
