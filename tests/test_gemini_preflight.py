"""Local preflight must not send requests or echo secrets."""
from pathlib import Path

import pytest

from scripts.check_gemini import config_errors, offline, preflight


SETTINGS = {
    "CSGUARD_JUDGE_MODE": "llm", "LLM_PROVIDER": "gemini",
    "CSGUARD_API_KEY": "platform-test-only", "LLM_API_KEY": "model-test-only",
    "LLM_MODEL": "offline-model", "LLM_DAILY_CALL_LIMIT": "20",
    "LLM_MIN_INTERVAL_SECONDS": "0.5",
}


@pytest.mark.parametrize("name,value", [
    ("LLM_PROVIDER", "mock"), ("CSGUARD_JUDGE_MODE", "rule"),
    ("LLM_API_KEY", " "), ("LLM_MODEL", ""), ("CSGUARD_API_KEY", ""),
    ("LLM_DAILY_CALL_LIMIT", "-1"), ("LLM_DAILY_CALL_LIMIT", "1.2"),
    ("LLM_MIN_INTERVAL_SECONDS", "nan"), ("LLM_MIN_INTERVAL_SECONDS", "inf"),
    ("LLM_MIN_INTERVAL_SECONDS", "-1"),
])
def test_bad_settings(name, value):
    errors = config_errors({**SETTINGS, name: value})
    assert len(errors) == 1 and name in errors[0]


def test_preflight_offline(monkeypatch, capsys):
    monkeypatch.setattr("app.adapters.llm.factory.load_dotenv", lambda: None)
    monkeypatch.setattr("httpx.Client.send", lambda *a, **kw: pytest.fail("network attempt"))
    for name, value in SETTINGS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("ALL_PROXY", "socks5://127.0.0.1:1080")
    monkeypatch.setenv("LLM_DAILY_CALL_LIMIT", "0")
    assert preflight() == 0
    monkeypatch.delenv("LLM_MODEL")
    assert preflight() == 1
    output = capsys.readouterr().out
    assert "WARNING" in output and "LLM_MODEL" in output
    assert "test-only" not in output


def test_offline_uses_private_temp_per_run(monkeypatch):
    paths = []

    def run(args, *, cwd, env):
        base = Path(args[args.index("--basetemp") + 1])
        assert base.parent.is_dir() and not base.exists()
        base.mkdir()
        paths.append(base)
        return len(paths) - 1

    monkeypatch.setattr("scripts.check_gemini.subprocess.call", run)
    assert offline() == 0
    assert offline() == 1
    assert paths[0].parent != paths[1].parent
    assert all(not path.parent.exists() for path in paths)
