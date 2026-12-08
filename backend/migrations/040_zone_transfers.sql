CREATE TABLE zone_transfers (
    booking_id bigint PRIMARY KEY REFERENCES zone_turns,
    check_id bigint NOT NULL,
    receiving_group text NOT NULL,
    accepted_by bigint NOT NULL REFERENCES users,
    note text NOT NULL,
    accepted_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (check_id,booking_id) REFERENCES fading_checks(id,booking_id)
);
