import asyncio
import pytest
from scripts import line_demo as demo


def test_rotate_preserves_credentials(tmp_path):
    path = tmp_path / ".env"
    demo.init(path)
    with pytest.raises(FileExistsError):
        demo.init(path)
    path.write_text(
        path.read_text().replace("NGROK_AUTHTOKEN=", "NGROK_AUTHTOKEN=test==")
    )
    before = demo.settings(path)
    assert before["LINE_PER_USER_PER_MINUTE"] == "20"
    assert before["LINE_DAILY_LIMIT"] == "300"
    demo.rotate(path)
    after = demo.settings(path)
    assert after.pop(demo.INVITE) != before.pop(demo.INVITE)
    assert before == after and after["NGROK_AUTHTOKEN"] == "test=="


def test_tunnel_scope(monkeypatch):
    monkeypatch.setenv("LINE_CHANNEL_ACCESS_TOKEN", "private")
    monkeypatch.setenv("LLM_API_KEY", "private")
    env = demo.agent_env("test")
    assert "private" not in env.values()
    assert env["NGROK_AUTHTOKEN"] == "test"
    args = demo.tunnel_args("ngrok")
    assert args[:5] == [
        "ngrok",
        "http",
        "http://127.0.0.1:18001",
        "--inspect=false",
        "--config",
    ]
    assert "web_addr: false" in (demo.FOLDER / "ngrok.yml").read_text()


def test_shutdown(monkeypatch):
    events = []

    class Server:
        started = False
        should_exit = False

        def __init__(self, config):
            assert config.port == 18001 and config.host == "127.0.0.1"
            assert not config.access_log

        async def serve(self):
            events.append("bound")
            self.started = True
            await asyncio.sleep(0.08)

    class Process:
        def __init__(self, args, env):
            events.append("tunnel")

        def poll(self):
            return None

        def terminate(self):
            events.append("stop")

        def wait(self, timeout):
            events.append("wait")

    monkeypatch.setattr(demo.uvicorn, "Server", Server)
    monkeypatch.setattr(demo.subprocess, "Popen", Process)
    asyncio.run(demo.run(None, "ngrok", "test"))
    assert events == ["bound", "tunnel", "stop", "wait"]


def test_missing_settings_no_network(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    demo.init(path)
    monkeypatch.setattr(demo, "ENV", path)
    monkeypatch.setattr(demo.sys, "argv", ["line_demo", "--start"])
    with pytest.raises(SystemExit, match="NGROK_AUTHTOKEN"):
        demo.main()
