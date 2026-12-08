from psycopg.errors import UniqueViolation

from core.errors import DomainError
from domain import booking_store
from domain.contracts import AcceptIn


def _existing_transfer(conn, booking_id):
    return conn.execute(
        "SELECT * FROM zone_transfers WHERE booking_id=%s", (booking_id,),
    ).fetchone()


def _replay(conn, booking, existing):
    """同一接席表的重复确认：回读已落库的那一笔，不新增记录。"""
    detail = booking_store.detail(conn, booking["id"])
    detail["idempotent_replay"] = True
    detail["confirmation"] = {
        "booking_id": booking["id"],
        "transfer_id": existing["booking_id"],
        "check_id": existing["check_id"],
        "receiving_group": existing["receiving_group"],
        "accepted_by": existing["accepted_by"],
        "accepted_at": existing["accepted_at"],
    }
    return detail


def deliver(conn, booking, body: AcceptIn, actor):
    # 幂等快路径：该表已有接席记录（两个助教同时提交时，后到的事务在
    # zone_turns 行锁释放后读到 handed；重试同样走到这里）。
    existing = _existing_transfer(conn, booking["id"])
    if existing is not None:
        if existing["receiving_group"] != body.receiving_group:
            raise DomainError(409, "This zone was already handed to another receiving group")
        return _replay(conn, booking, existing)

    if booking["state"] != "ready":
        raise DomainError(409, "The incoming group requires a complete faded strip check")
    if booking["next_group"] != body.receiving_group:
        raise DomainError(409, "Handoff must go to the booked incoming group")
    last = conn.execute("SELECT * FROM fading_checks WHERE booking_id=%s ORDER BY minute DESC LIMIT 1",
                      (booking["id"],)).fetchone()
    if last["verdict"] != "clean" or last["measured_by"] == actor:
        raise DomainError(409, "An independent account must receive the verified zone")

    try:
        # 保存点兜底：即使行锁顺序出现意外竞争，唯一主键也保证只落一笔，
        # 冲突后回滚到保存点并按已存在记录幂等回放。
        with conn.transaction():
            conn.execute(
                "INSERT INTO zone_transfers(booking_id,check_id,receiving_group,accepted_by,note) "
                "VALUES (%s,%s,%s,%s,%s)",
                (booking["id"], last["id"], body.receiving_group, actor, body.note),
            )
            conn.execute("UPDATE zone_turns SET state='handed' WHERE id=%s", (booking["id"],))
    except UniqueViolation:
        existing = _existing_transfer(conn, booking["id"])
        if existing is not None and existing["receiving_group"] == body.receiving_group:
            return _replay(conn, booking, existing)
        raise DomainError(409, "Confirmation for this handoff table already exists") from None

    return booking_store.detail(conn, booking["id"])
