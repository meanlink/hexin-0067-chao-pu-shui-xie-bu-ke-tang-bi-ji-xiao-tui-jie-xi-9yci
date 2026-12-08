CREATE TABLE zone_turns (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    reference text NOT NULL UNIQUE,
    zone_code text NOT NULL REFERENCES cloth_zones,
    next_group text NOT NULL,
    departing_group text NOT NULL CHECK (departing_group <> next_group),
    vent_open boolean NOT NULL,
    stroke_layers integer NOT NULL CHECK (stroke_layers BETWEEN 1 AND 4),
    requested_by bigint NOT NULL REFERENCES users,
    job_id bigint UNIQUE REFERENCES jobs,
    state text NOT NULL DEFAULT 'queued'
        CHECK (state IN ('queued','waiting','retry','ready','handed','unsupported')),
    suggested_minute integer CHECK (suggested_minute BETWEEN 1 AND 12),
    model_digest text
);
CREATE UNIQUE INDEX one_open_turn_per_zone ON zone_turns(zone_code)
    WHERE state IN ('queued','waiting','retry','ready');
CREATE TABLE wait_probabilities (
    booking_id bigint NOT NULL REFERENCES zone_turns,
    minute integer NOT NULL CHECK (minute BETWEEN 1 AND 12),
    hazard double precision NOT NULL CHECK (hazard BETWEEN 0 AND 1),
    faded_probability double precision NOT NULL CHECK (faded_probability BETWEEN 0 AND 1),
    PRIMARY KEY (booking_id,minute)
);
