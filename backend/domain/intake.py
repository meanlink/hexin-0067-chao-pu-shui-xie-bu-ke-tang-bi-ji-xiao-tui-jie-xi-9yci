from core.jobs import enqueue
from domain import zones
from domain.contracts import BookingIn


def reserve(conn,body: BookingIn,actor):
    zones.zone(conn,body.zone_code,lock=True)
    row=conn.execute(
        "INSERT INTO zone_turns(reference,zone_code,next_group,departing_group,vent_open,stroke_layers,requested_by) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id",
        (body.reference,body.zone_code,body.next_group,body.departing_group,body.vent_open,body.stroke_layers,actor),
    ).fetchone()
    job=enqueue(conn,"estimate_cloth_fade",{"booking_id":row["id"]})
    conn.execute("UPDATE zone_turns SET job_id=%s WHERE id=%s",(job["id"],row["id"]))
    return {"booking_id":row["id"],"job_id":job["id"]}
