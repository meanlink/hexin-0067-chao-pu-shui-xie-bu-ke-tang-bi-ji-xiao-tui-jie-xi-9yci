from core.errors import DomainError
from domain import booking_store, zones
from domain.contracts import DividerIn, FadeIn


def last_check(conn, booking_id):
    return conn.execute(
        "SELECT * FROM fading_checks WHERE booking_id=%s ORDER BY minute DESC LIMIT 1", (booking_id,),
    ).fetchone()


def isolate(conn, booking, body: DividerIn, actor):
    previous = last_check(conn, booking["id"])
    if booking["state"] != "retry" or previous is None or previous["verdict"] != "edge_transfer":
        raise DomainError(409, "Re-isolation is required only after a damp crossover")
    if body.minute <= previous["minute"]:
        raise DomainError(409, "The divider must be placed after the transferred mark was found")
    return conn.execute(
        "INSERT INTO cloth_dividers(booking_id,check_id,divider_code,installed_minute,installed_by) "
        "VALUES (%s,%s,%s,%s,%s) RETURNING *",
        (booking["id"], previous["id"], body.divider_code, body.minute, actor),
    ).fetchone()


def classify(contrasts, limit, adjacent_wet):
    if adjacent_wet:
        return "edge_transfer"
    if max(contrasts) > limit or max(contrasts) - min(contrasts) > 65:
        return "visible_ghost"
    return "clean"


def record(conn, booking, body: FadeIn, actor):
    if booking["state"] not in {"waiting", "retry"}:
        raise DomainError(409, "Only a waiting or retrying strip can receive a fade check")
    if body.minute < booking["suggested_minute"]:
        raise DomainError(409, "Fade check is before the forecast turnover minute")
    previous = last_check(conn, booking["id"])
    if previous and body.minute <= previous["minute"]:
        raise DomainError(409, "The next fade check must be a later fresh observation")
    if previous and previous["verdict"] == "edge_transfer":
        divider = conn.execute(
            "SELECT installed_minute FROM cloth_dividers WHERE booking_id=%s AND check_id=%s",
            (booking["id"], previous["id"]),
        ).fetchone()
        if divider is None or body.minute <= divider["installed_minute"]:
            raise DomainError(409, "Set a physical divider and repeat after the strip is isolated")
    zone = zones.zone(conn, booking["zone_code"])
    verdict = classify(body.contrasts, zone["ghost_limit"], body.adjacent_wet)
    check = conn.execute(
        "INSERT INTO fading_checks(booking_id,minute,adjacent_wet,verdict,measured_by) "
        "VALUES (%s,%s,%s,%s,%s) RETURNING id",
        (booking["id"], body.minute, body.adjacent_wet, verdict, actor),
    ).fetchone()
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO contrast_marks(check_id,stroke,contrast_milli) VALUES (%s,%s,%s)",
            [(check["id"], i, contrast) for i, contrast in enumerate(body.contrasts, 1)],
        )
    conn.execute(
        "UPDATE zone_turns SET state=%s WHERE id=%s", ("ready" if verdict == "clean" else "retry", booking["id"]),
    )
    return booking_store.detail(conn, booking["id"])
