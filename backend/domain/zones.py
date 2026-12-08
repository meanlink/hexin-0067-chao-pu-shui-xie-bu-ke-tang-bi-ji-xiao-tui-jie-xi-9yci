from core.errors import DomainError


def zone(conn,code,*,lock=False):
    sql="SELECT * FROM cloth_zones WHERE code=%s"
    if lock:
        sql+=" FOR UPDATE"
    row=conn.execute(sql,(code,)).fetchone()
    if row is None:
        raise DomainError(404,"Cloth practice zone not found")
    return row


def inventory(conn,code):
    row=zone(conn,code)
    row["booking"]=conn.execute(
        "SELECT id,reference,next_group,state FROM zone_turns WHERE zone_code=%s "
        "AND state IN ('queued','waiting','retry','ready')",(code,),
    ).fetchone()
    return row


def history(conn):
    return conn.execute("SELECT * FROM fade_examples ORDER BY code").fetchall()
