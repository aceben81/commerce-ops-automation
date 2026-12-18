"""배송 단계 정규화. 모르는 문자열이나 조회 없음으로 집하를 추정하지 않는다."""

STAGES = ("INVOICED", "PICKED_UP", "IN_TRANSIT", "DELIVERED")
LABELS = {
    "송장발급": "INVOICED",
    "집하": "PICKED_UP",
    "간선상차": "IN_TRANSIT",
    "간선하차": "IN_TRANSIT",
    "배송출발": "IN_TRANSIT",
    "배송완료": "DELIVERED",
}


def stage_for(status: str, delivered: bool = False) -> str | None:
    if delivered:
        return "DELIVERED"
    return status if status in STAGES else LABELS.get(status)


def legacy_status(order) -> str:
    if order.status == "CANCELED":
        return "CANCELED"
    if order.review_reason == "MIGRATION_MISSING_DELIVERED_SHIPMENT" and order.shipment is None:
        return "DELIVERED"
    if order.review_reason == "MIGRATION_MISSING_SHIPPED_SHIPMENT" and order.shipment is None:
        return "SHIPPED"
    if order.shipment is None:
        return order.status
    return "DELIVERED" if order.shipment.stage == "DELIVERED" else "SHIPPED"


def add_review_reason(order, reason: str) -> bool:
    """기존 이관 검토 사유를 보존하고 새로운 사유만 추가한다."""
    reasons = order.review_reason.split("|") if order.review_reason else []
    if reason in reasons:
        return False
    order.review_reason = "|".join([*reasons, reason])
    return True
