from fastapi.testclient import TestClient
from typer.testing import CliRunner

from afcc import __version__
from afcc.cli import app
from afcc.server import app as server_app


def test_version_long_option():
    result = CliRunner().invoke(app, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.stdout


def test_version_short_option():
    result = CliRunner().invoke(app, ["-v"])
    assert result.exit_code == 0
    assert __version__ in result.stdout


def test_gateway_home_page():
    response = TestClient(server_app).get("/")
    assert response.status_code == 200
    assert "Gateway ativo" in response.text
    assert "/admin" in response.text
    assert "/health" in response.text


def test_favicon_does_not_return_404():
    response = TestClient(server_app).get("/favicon.ico")
    assert response.status_code == 204
