from core.errors import DomainError


def booking(conn,item,*,lock=False):
    sql="SELECT * FROM zone_turns WHERE id=%s"
    if lock:
        sql+=" FOR UPDATE"
    row=conn.execute(sql,(item,)).fetchone()
    if row is None:
        raise DomainError(404,"Water transition booking not found")
    return row


def detail(conn,item):
    row=booking(conn,item)
    row["waiting_curve"]=conn.execute(
        "SELECT minute,hazard,faded_probability FROM wait_probabilities WHERE booking_id=%s ORDER BY minute",(item,),
    ).fetchall()
    row["tests"]=conn.execute(
        "SELECT c.*,ARRAY(SELECT w.contrast_milli FROM contrast_marks w WHERE w.check_id=c.id ORDER BY stroke) AS contrasts "
        "FROM fading_checks c WHERE c.booking_id=%s ORDER BY minute",(item,),
    ).fetchall()
    row["dividers"]=conn.execute(
        "SELECT * FROM cloth_dividers WHERE booking_id=%s ORDER BY installed_minute",(item,),
    ).fetchall()
    row["handoff"]=conn.execute("SELECT * FROM zone_transfers WHERE booking_id=%s",(item,)).fetchone()
    row["actions"]=conn.execute(
        "SELECT id,action,minute,payload,actor,created_at "
        "FROM turn_actions WHERE booking_id=%s ORDER BY id",(item,),
    ).fetchall()
    row["arrangement_snapshot"]=conn.execute(
        "SELECT plan_date,candidate_minute,confidence,history_rate,batch_size,batch_clean,"
        "confidence_ok,history_ok,fulfillable,disposition,created_at "
        "FROM handoff_arrangements WHERE booking_id=%s ORDER BY plan_date DESC LIMIT 1",(item,),
    ).fetchone()
    return row
