CREATE TABLE fading_checks (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    booking_id bigint NOT NULL REFERENCES zone_turns,
    minute integer NOT NULL CHECK (minute BETWEEN 1 AND 45),
    adjacent_wet boolean NOT NULL,
    verdict text NOT NULL CHECK (verdict IN ('clean','edge_transfer','visible_ghost')),
    measured_by bigint NOT NULL REFERENCES users,
    UNIQUE (booking_id,minute),
    UNIQUE (id,booking_id),
    CHECK ((verdict='edge_transfer') = adjacent_wet)
);
CREATE TABLE contrast_marks (
    check_id bigint NOT NULL REFERENCES fading_checks,
    stroke smallint NOT NULL CHECK (stroke BETWEEN 1 AND 5),
    contrast_milli integer NOT NULL CHECK (contrast_milli BETWEEN 0 AND 1000),
    PRIMARY KEY (check_id,stroke)
);

CREATE TABLE cloth_dividers (
    booking_id bigint NOT NULL REFERENCES zone_turns,
    check_id bigint NOT NULL,
    divider_code text NOT NULL UNIQUE,
    installed_minute integer NOT NULL CHECK (installed_minute BETWEEN 1 AND 44),
    installed_by bigint NOT NULL REFERENCES users,
    PRIMARY KEY (booking_id,check_id),
    FOREIGN KEY (check_id,booking_id) REFERENCES fading_checks(id,booking_id)
);
