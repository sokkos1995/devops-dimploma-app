from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.settings import Settings


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        data_dir=tmp_path,
        simulator_enabled=False,
        simulator_token="test-token",
        simulator_interval=5,
        app_url="http://127.0.0.1:8000",
    )
    application = create_app(settings)
    with TestClient(application) as test_client:
        yield test_client
