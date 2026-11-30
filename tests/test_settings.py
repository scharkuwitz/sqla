from pathlib import Path

import pytest

from workhub_agent.settings import Settings

ENV_EXAMPLE = Path(__file__).resolve().parent.parent / ".env.example"
SECRETS = {
    "openai_api_key": "sk-test",
    "database_url": "postgresql://u:p@h/db",
    "jwt_secret": "x" * 32,
}


@pytest.fixture(autouse=True)
def _isolated_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Values from the shell environment would otherwise override the defaults under test."""
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)


def _example_entries() -> dict[str, str]:
    entries: dict[str, str] = {}
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            key, _, value = line.partition("=")
            entries[key.strip().lower()] = value.strip()
    return entries


def test_env_example_lists_exactly_the_settings_fields() -> None:
    assert set(_example_entries()) == set(Settings.model_fields)


def test_env_example_values_are_the_defaults() -> None:
    examples = _example_entries()
    defaults = Settings(_env_file=None, **SECRETS)  # pyright: ignore[reportCallIssue]
    from_example = Settings(
        _env_file=None,  # pyright: ignore[reportCallIssue]
        **{k: v for k, v in examples.items() if k not in SECRETS and v} | SECRETS,
    )
    assert from_example == defaults


def test_short_jwt_secret_is_rejected() -> None:
    with pytest.raises(ValueError, match="JWT_SECRET"):
        Settings(_env_file=None, **(SECRETS | {"jwt_secret": "short"}))  # pyright: ignore[reportCallIssue]
