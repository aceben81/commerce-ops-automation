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


def pytest_addoption(parser):
    parser.addoption("--live", action="store_true", default=False, help="실제 LLM API 를 부르는 시험도 돌린다(키 필요, 과금)")


def pytest_configure(config):
    config.addinivalue_line("markers", "live: 실제 LLM API 를 부르는 시험(--live 일 때만)")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--live"):
        return
    skip_live = pytest.mark.skip(reason="실제 API 시험 — --live 로만 돈다")
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip_live)
