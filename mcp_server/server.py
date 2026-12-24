"""운영 조회용 MCP 서버 (읽기 전용).

Claude Desktop / Claude Code에서 "오늘 미출고 몇 건?" 같은 질문을 하면 이 도구들을 호출한다.
DB 접속 정보는 환경변수 DATABASE_URL로만 받는다(.mcp.json에 값을 적지 않는다).
실행: python -m mcp_server.server   (stdio)

폴더 이름을 `mcp/`로 하면 설치된 mcp 패키지를 가려서 import가 깨지므로 `mcp_server/`로 둔다.
"""

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations

from app import queries
from app.config import get_settings
from app.db import Base, make_engine, make_session_factory
from app.jobs import current_time

settings = get_settings()
engine = make_engine(settings.database_url)
Base.metadata.create_all(engine)
SessionLocal = make_session_factory(engine)

server = MCPServer("commerce-ops")
READ_ONLY = ToolAnnotations(readOnlyHint=True, idempotentHint=True)


def _run(fn):
    with SessionLocal() as s:
        return fn(s, settings, current_time())


@server.tool(title="미출고 주문 조회", annotations=READ_ONLY)
def unshipped_orders() -> list[dict]:
    """주문 후 기준일(UNSHIPPED_AFTER_DAYS)이 지났는데 송장이 없는 주문 목록."""
    return _run(queries.unshipped_orders)


@server.tool(title="배송 지연 목록", annotations=READ_ONLY)
def delayed_shipments() -> list[dict]:
    """미집하(PICKUP_AFTER_DAYS)와 집하 이후 지연(STALLED_AFTER_DAYS)을 delay_kind로 구분. 취소·수동 확인 제외. 오래 멈춘 순."""
    return _run(queries.delayed_shipments)


@server.tool(title="품절 임박 상품", annotations=READ_ONLY)
def low_stock_products() -> list[dict]:
    """재고+입고예정으로 버틸 수 있는 일수가 리드타임+안전일수보다 짧은 상품."""
    return _run(queries.low_stock)


@server.tool(title="발주 추천", annotations=READ_ONLY)
def reorder_suggestions() -> list[dict]:
    """최근 판매량 기준 발주 추천 수량(발주 단위로 올림). 추천일 뿐 발주는 하지 않는다."""
    return _run(queries.reorder_suggestions)


if __name__ == "__main__":
    server.run()
