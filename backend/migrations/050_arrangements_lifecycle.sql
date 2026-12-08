-- 050: 可兑现接席安排
-- 当天排程需要按创建日筛选；换干布/顺延/换班/撤班需要留痕，
-- 且换班以“保留原班次、派生新班次”的方式进行，原预约与接席记录不被改写。

ALTER TABLE zone_turns ADD COLUMN IF NOT EXISTS created_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE zone_turns ADD COLUMN IF NOT EXISTS dry_cloth boolean NOT NULL DEFAULT false;
ALTER TABLE zone_turns ADD COLUMN IF NOT EXISTS change_of bigint REFERENCES zone_turns(id);

-- 新增 cancelled（撤班）与 changed（换班后原班次冻结）两种生命周期状态
ALTER TABLE zone_turns DROP CONSTRAINT IF EXISTS zone_turns_state_check;
ALTER TABLE zone_turns ADD CONSTRAINT zone_turns_state_check
    CHECK (state IN ('queued','waiting','retry','ready','handed','unsupported','cancelled','changed'));

-- 顺延/复测分钟与 FadeIn 的 1..45 保持同一域
ALTER TABLE zone_turns DROP CONSTRAINT IF EXISTS zone_turns_suggested_minute_check;
ALTER TABLE zone_turns ADD CONSTRAINT zone_turns_suggested_minute_check
    CHECK (suggested_minute BETWEEN 1 AND 45);

-- 班次生命周期动作日志：顺延、换干布、撤班、换班，只追加不覆盖
CREATE TABLE IF NOT EXISTS turn_actions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    booking_id bigint NOT NULL REFERENCES zone_turns,
    action text NOT NULL CHECK (action IN ('defer','dry_cloth','cancel','change')),
    actor bigint NOT NULL REFERENCES users,
    minute integer CHECK (minute BETWEEN 1 AND 45),
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS turn_actions_booking_idx ON turn_actions(booking_id, id);

-- 当天接席安排表快照：每个班次每天一行，重复生成按 (booking_id, plan_date) 幂等更新
CREATE TABLE IF NOT EXISTS handoff_arrangements (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    booking_id bigint NOT NULL REFERENCES zone_turns,
    plan_date date NOT NULL,
    candidate_minute integer,
    confidence double precision NOT NULL DEFAULT 0,
    history_rate double precision NOT NULL DEFAULT 0,
    batch_size integer NOT NULL DEFAULT 0,
    batch_clean integer NOT NULL DEFAULT 0,
    confidence_ok boolean NOT NULL,
    history_ok boolean NOT NULL,
    fulfillable boolean NOT NULL DEFAULT false,
    disposition text NOT NULL CHECK (disposition IN (
        'committable','uncertain','no_forecast','ready','handed',
        'cancelled','changed','unsupported','dry_cloth'
    )),
    thresholds jsonb NOT NULL DEFAULT '{}'::jsonb,
    digest text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (booking_id, plan_date)
);
