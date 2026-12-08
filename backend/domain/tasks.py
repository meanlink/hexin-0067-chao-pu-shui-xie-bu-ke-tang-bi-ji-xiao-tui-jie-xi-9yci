from core.errors import DomainError
from domain.planning import plan


def run(conn,kind,payload):
    if kind=="estimate_cloth_fade":
        return plan(conn,payload["booking_id"])
    raise DomainError(400,"Unknown worker calculation")
