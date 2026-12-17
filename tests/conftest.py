import pytest

from app import create_app
from app.config import Config


@pytest.fixture
def client(tmp_path):
    db_path = tmp_path / "test_lumi.db"
    config = Config(database_url=f"sqlite:///{db_path}", debug=True, tick_seconds=300)
    app = create_app(config)
    app.config["TESTING"] = True

    with app.test_client() as c:
        yield c
