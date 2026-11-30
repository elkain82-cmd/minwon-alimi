import pytest

from src.domain.errors import BusinessError
from src.infrastructure.config.env import load_dotenv, require_env


def test_loads_values_without_overriding_existing(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text(
        "# 주석\nA_KEY=from_file\nB_KEY = spaced \nEXISTING=file\nEMPTY=\nNO_EQUALS\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("EXISTING", "from_shell")
    for key in ("A_KEY", "B_KEY", "EMPTY"):
        monkeypatch.delenv(key, raising=False)

    load_dotenv(path)

    import os

    assert os.environ["A_KEY"] == "from_file"
    assert os.environ["B_KEY"] == "spaced"
    # Actions처럼 환경변수가 이미 주어진 곳에서는 그 값이 우선해야 한다
    assert os.environ["EXISTING"] == "from_shell"
    assert "EMPTY" not in os.environ


def test_missing_file_is_ignored(tmp_path):
    load_dotenv(tmp_path / "missing.env")


def test_require_env_returns_value(monkeypatch):
    monkeypatch.setenv("SOME_KEY", "v")

    assert require_env("SOME_KEY") == "v"


def test_require_env_raises_with_name(monkeypatch):
    monkeypatch.delenv("SOME_KEY", raising=False)

    with pytest.raises(BusinessError, match="SOME_KEY"):
        require_env("SOME_KEY")
