from domain.demo import reference


def seed(conn):
    with conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO cloth_zones(code,label,cloth_ref,weave,ghost_limit) VALUES (%s,%s,%s,%s,%s) ON CONFLICT (code) DO NOTHING",
            [("STRIP-NORTH","同布北侧笔迹区","CLOTH-7","open",115),
             ("STRIP-SOUTH","同布南侧笔迹区","CLOTH-7","open",115),
             ("STRIP-DENSE","密织演练布条","CLOTH-9","dense",95)],
        )
        cursor.executemany(
            "INSERT INTO fade_examples(code,weave,vent_open,stroke_layers,end_minute,observed_fade) "
            "VALUES (%s,%s,%s,%s,%s,%s) ON CONFLICT (code) DO NOTHING",reference(),
        )
