from core.errors import DomainError
from domain import booking_store
from domain.contracts import AcceptIn


def deliver(conn,booking,body: AcceptIn,actor):
    if booking["state"]!="ready":
        raise DomainError(409,"The incoming group requires a complete faded strip check")
    if booking["next_group"]!=body.receiving_group:
        raise DomainError(409,"Handoff must go to the booked incoming group")
    last=conn.execute("SELECT * FROM fading_checks WHERE booking_id=%s ORDER BY minute DESC LIMIT 1",
                      (booking["id"],)).fetchone()
    if last["verdict"]!="clean" or last["measured_by"]==actor:
        raise DomainError(409,"An independent account must receive the verified zone")
    conn.execute("INSERT INTO zone_transfers(booking_id,check_id,receiving_group,accepted_by,note) VALUES (%s,%s,%s,%s,%s)",
                 (booking["id"],last["id"],body.receiving_group,actor,body.note))
    conn.execute("UPDATE zone_turns SET state='handed' WHERE id=%s",(booking["id"],))
    return booking_store.detail(conn,booking["id"])
