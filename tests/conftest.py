from datetime import datetime

import pytest

from app.db import Base, make_engine, make_session_factory

NOW = datetime(2026, 12, 14, 9, 0)


@pytest.fixture
def session():
    engine = make_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = make_session_factory(engine)()
    yield s
    s.close()
