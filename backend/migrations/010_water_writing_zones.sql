CREATE TABLE cloth_zones (
    code text PRIMARY KEY,
    label text NOT NULL,
    cloth_ref text NOT NULL,
    weave text NOT NULL CHECK (weave IN ('open','dense')),
    ghost_limit integer NOT NULL CHECK (ghost_limit BETWEEN 30 AND 300)
);
CREATE TABLE fade_examples (
    code text PRIMARY KEY,
    weave text NOT NULL CHECK (weave IN ('open','dense')),
    vent_open boolean NOT NULL,
    stroke_layers integer NOT NULL CHECK (stroke_layers BETWEEN 1 AND 4),
    end_minute integer NOT NULL CHECK (end_minute BETWEEN 1 AND 12),
    observed_fade boolean NOT NULL
);
