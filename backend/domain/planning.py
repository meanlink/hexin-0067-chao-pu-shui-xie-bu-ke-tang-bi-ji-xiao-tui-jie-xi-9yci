from domain import zones, booking_store, hazard


def plan(conn,item):
    booking=booking_store.booking(conn,item,lock=True)
    if booking["state"]!="queued":
        return {"state":booking["state"],"processed":False}
    zone=zones.zone(conn,booking["zone_code"])
    history=zones.history(conn)
    vent_open=booking["vent_open"]
    try:
        due,curve,digest,censored,periods=hazard.estimate(history,zone["weave"],vent_open,booking["stroke_layers"])
    except ValueError as error:
        conn.execute("UPDATE zone_turns SET state='unsupported' WHERE id=%s",(item,))
        return {"state":"unsupported","reason":str(error)}
    with conn.cursor() as cursor:
        cursor.executemany("INSERT INTO wait_probabilities(booking_id,minute,hazard,faded_probability) "
                           "VALUES (%s,%s,%s,%s)",[(item,*row) for row in curve])
    state="waiting" if due is not None else "unsupported"
    conn.execute("UPDATE zone_turns SET state=%s,suggested_minute=%s,model_digest=%s WHERE id=%s",
                 (state,due,digest,item))
    return {"state":state,"method":"Discrete-time person-period logistic hazard","earliest_minute":due,
            "reference_rows":len(history),"censored":censored,"at_risk_rows":periods,"digest":digest,
            "curve":[{"minute":m,"hazard":h,"faded_probability":p} for m,h,p in curve]}
