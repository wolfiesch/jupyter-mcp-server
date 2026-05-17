# Copyright (c) 2023-2024 Datalayer, Inc.
#
# BSD 3-Clause License

from http import HTTPStatus

from click.testing import CliRunner
from starlette.testclient import TestClient

from jupyter_mcp_server import server


def _start_kwargs(**overrides: object) -> dict[str, object]:
    kwargs: dict[str, object] = {
        "transport": "streamable-http",
        "start_new_runtime": False,
        "runtime_url": "http://localhost:8888",
        "runtime_id": None,
        "runtime_token": None,
        "document_url": "http://localhost:8888",
        "document_id": "notebook.ipynb",
        "document_token": None,
        "port": 4040,
        "host": server.DEFAULT_HTTP_HOST,
        "server_token": None,
        "allowed_hosts": "",
        "allowed_origins": "",
        "provider": "jupyter",
    }
    kwargs.update(overrides)
    return kwargs


def _client(
    *,
    allowed_hosts: tuple[str, ...] = ("localhost",),
    allowed_origins: tuple[str, ...] = (),
    server_token: str | None = None,
) -> TestClient:
    server.mcp.configure_http_security(
        allowed_hosts=allowed_hosts,
        allowed_origins=allowed_origins,
        server_token=server_token,
    )
    return TestClient(server.mcp.streamable_http_app(), base_url="http://localhost")


def test_http_rejects_disallowed_host() -> None:
    client = _client()

    response = client.get("/api/healthz", headers={"host": "evil.example"})

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert response.json()["error"] == "Host is not allowed."


def test_http_token_protects_non_health_routes() -> None:
    client = _client(server_token="test-token")

    missing_token = client.delete("/api/stop")
    valid_bearer = client.delete(
        "/api/stop",
        headers={"Authorization": "Bearer test-token"},
    )
    valid_api_key = client.delete(
        "/api/stop",
        headers={"X-API-Key": "test-token"},
    )
    health = client.get("/api/healthz")

    assert missing_token.status_code == HTTPStatus.UNAUTHORIZED
    assert valid_bearer.status_code == HTTPStatus.OK
    assert valid_api_key.status_code == HTTPStatus.OK
    assert health.status_code == HTTPStatus.OK


def test_cors_is_restricted_to_configured_origins() -> None:
    client = _client(allowed_origins=("https://trusted.example",))

    trusted = client.options(
        "/mcp",
        headers={
            "Origin": "https://trusted.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    denied = client.options(
        "/mcp",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
        },
    )

    assert trusted.status_code == HTTPStatus.OK
    assert trusted.headers["access-control-allow-origin"] == "https://trusted.example"
    assert "access-control-allow-origin" not in denied.headers


def test_streamable_http_defaults_to_loopback(monkeypatch) -> None:
    calls: dict[str, object] = {}

    def fake_run(app: object, host: str, port: int) -> None:
        calls["app"] = app
        calls["host"] = host
        calls["port"] = port

    monkeypatch.setattr(server.uvicorn, "run", fake_run)

    assert server.start_command.callback is not None
    server.start_command.callback(**_start_kwargs())

    assert calls["host"] == "127.0.0.1"
    assert calls["port"] == 4040


def test_remote_http_bind_requires_token_and_allowed_hosts(monkeypatch) -> None:
    calls: dict[str, object] = {}

    def fake_run(app: object, host: str, port: int) -> None:
        calls["app"] = app
        calls["host"] = host
        calls["port"] = port

    monkeypatch.setattr(server.uvicorn, "run", fake_run)
    runner = CliRunner()

    missing_token = runner.invoke(
        server.start_command,
        [
            "--transport",
            "streamable-http",
            "--host",
            "0.0.0.0",
            "--start-new-runtime",
            "false",
        ],
    )
    missing_hosts = runner.invoke(
        server.start_command,
        [
            "--transport",
            "streamable-http",
            "--host",
            "0.0.0.0",
            "--server-token",
            "secret",
            "--start-new-runtime",
            "false",
        ],
    )
    assert server.start_command.callback is not None
    server.start_command.callback(
        **_start_kwargs(
            host="0.0.0.0",
            server_token="test-token",
            allowed_hosts="mcp.example.com",
        )
    )

    assert missing_token.exit_code != 0
    assert "Remote HTTP binds require --server-token" in missing_token.output
    assert missing_hosts.exit_code != 0
    assert "Remote HTTP binds require --allowed-hosts" in missing_hosts.output
    assert calls["host"] == "0.0.0.0"
