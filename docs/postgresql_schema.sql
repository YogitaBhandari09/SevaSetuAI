-- SevaSetu AI — PostgreSQL operational schema (reference DDL)
-- The application creates these tables through SQLAlchemy metadata
-- (backend/app/models/models.py); this file documents the equivalent schema,
-- constraints, and indexes for operations and audits. All rows are MOCK demo data.
--
-- Apply only to a dedicated demo database, e.g.:
--   psql "$DATABASE_URL" -f docs/postgresql_schema.sql

CREATE TABLE IF NOT EXISTS customers (
    id               SERIAL PRIMARY KEY,
    name             VARCHAR(120) NOT NULL,
    phone            VARCHAR(30)  NOT NULL UNIQUE,
    preferred_language VARCHAR(5) NOT NULL DEFAULT 'en',
    opt_out          BOOLEAN      NOT NULL DEFAULT FALSE,
    opt_out_reason   VARCHAR(240),
    opt_out_at       TIMESTAMP,
    created_at       TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at       TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_customers_phone ON customers (phone);

CREATE TABLE IF NOT EXISTS technicians (
    id                 SERIAL PRIMARY KEY,
    name               VARCHAR(120) NOT NULL,
    skills             VARCHAR(300) NOT NULL,
    phone              VARCHAR(30)  NOT NULL,
    active             BOOLEAN      NOT NULL DEFAULT TRUE,
    max_visits_per_day INTEGER      NOT NULL DEFAULT 4,
    created_at         TIMESTAMP    NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS visits (
    id                   SERIAL PRIMARY KEY,
    reference            VARCHAR(20) NOT NULL UNIQUE,
    customer_id          INTEGER NOT NULL REFERENCES customers (id),
    technician_id        INTEGER REFERENCES technicians (id),
    slot_date            DATE NOT NULL,
    slot_code            VARCHAR(16),
    status               VARCHAR(30) NOT NULL DEFAULT 'scheduled',
    appliance_type       VARCHAR(40),
    problem              VARCHAR(80),
    address              VARCHAR(300),
    landmark             VARCHAR(160),
    preferred_time_slot  VARCHAR(16),
    language             VARCHAR(5) NOT NULL DEFAULT 'en',
    is_urgent            BOOLEAN NOT NULL DEFAULT FALSE,
    requires_human       BOOLEAN NOT NULL DEFAULT FALSE,
    decision_reason      VARCHAR(300) NOT NULL DEFAULT '',
    source               VARCHAR(24) NOT NULL DEFAULT 'initial_booking',
    call_attempts        INTEGER NOT NULL DEFAULT 0,
    follow_up_due        BOOLEAN NOT NULL DEFAULT FALSE,
    created_at           TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at           TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_visits_reference ON visits (reference);
CREATE INDEX IF NOT EXISTS ix_visits_slot_date ON visits (slot_date);
CREATE INDEX IF NOT EXISTS ix_visits_date_status ON visits (slot_date, status);
CREATE INDEX IF NOT EXISTS ix_visits_tech_date ON visits (technician_id, slot_date);

CREATE TABLE IF NOT EXISTS technician_slots (
    id            SERIAL PRIMARY KEY,
    technician_id INTEGER NOT NULL REFERENCES technicians (id),
    slot_date     DATE NOT NULL,
    slot_code     VARCHAR(16) NOT NULL,
    status        VARCHAR(20) NOT NULL DEFAULT 'available',
    capacity      INTEGER NOT NULL DEFAULT 1,
    visit_id      INTEGER REFERENCES visits (id),
    created_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_technician_slot UNIQUE (technician_id, slot_date, slot_code)
);
CREATE INDEX IF NOT EXISTS ix_technician_slots_date_status
    ON technician_slots (slot_date, status);
-- At most one active reserved booking per technician/date/slot.
CREATE UNIQUE INDEX IF NOT EXISTS uq_active_slot_booking
    ON technician_slots (technician_id, slot_date, slot_code)
    WHERE status = 'reserved';

CREATE TABLE IF NOT EXISTS waiting_list (
    id                  SERIAL PRIMARY KEY,
    customer_id         INTEGER NOT NULL REFERENCES customers (id),
    appliance_type      VARCHAR(40) NOT NULL,
    problem             VARCHAR(80) NOT NULL,
    preferred_time_slot VARCHAR(16),
    address             VARCHAR(300),
    landmark            VARCHAR(160),
    priority            INTEGER NOT NULL DEFAULT 5,
    status              VARCHAR(20) NOT NULL DEFAULT 'waiting',
    assigned_visit_id   INTEGER REFERENCES visits (id),
    notes               TEXT NOT NULL DEFAULT '',
    created_at          TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_waiting_list_status_priority
    ON waiting_list (status, priority);

CREATE TABLE IF NOT EXISTS call_responses (
    id          SERIAL PRIMARY KEY,
    call_id     VARCHAR(40) NOT NULL,
    visit_id    INTEGER NOT NULL REFERENCES visits (id),
    customer_id INTEGER NOT NULL REFERENCES customers (id),
    stage       VARCHAR(30) NOT NULL,
    input_type  VARCHAR(20) NOT NULL,
    user_input  TEXT NOT NULL DEFAULT '',
    outcome     VARCHAR(40) NOT NULL,
    key_pressed VARCHAR(4),
    agent_message TEXT NOT NULL DEFAULT '',
    created_at  TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_call_responses_call_id ON call_responses (call_id);
CREATE INDEX IF NOT EXISTS ix_call_responses_visit_created
    ON call_responses (visit_id, created_at);

CREATE TABLE IF NOT EXISTS final_schedule (
    id              SERIAL PRIMARY KEY,
    visit_id        INTEGER NOT NULL UNIQUE REFERENCES visits (id),
    customer_id     INTEGER NOT NULL REFERENCES customers (id),
    technician_id   INTEGER NOT NULL REFERENCES technicians (id),
    slot_date       DATE NOT NULL,
    slot_code       VARCHAR(16) NOT NULL,
    status          VARCHAR(30) NOT NULL DEFAULT 'confirmed',
    decision_reason VARCHAR(300) NOT NULL DEFAULT '',
    created_at      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS ix_final_schedule_slot_date ON final_schedule (slot_date);
CREATE INDEX IF NOT EXISTS ix_final_schedule_date_tech
    ON final_schedule (slot_date, technician_id);

-- Technician-wise schedule for tomorrow (also in scripts/demo_schedule_query.sql).
SELECT
    t.name AS technician,
    t.skills,
    COUNT(v.id) AS assigned_visits,
    STRING_AGG(
        COALESCE(v.slot_code, 'NO SLOT') || ': ' || c.name || ' (' || v.status || ')',
        ' | ' ORDER BY v.slot_code, v.id
    ) AS schedule
FROM technicians t
LEFT JOIN visits v
       ON v.technician_id = t.id
      AND v.slot_date = CURRENT_DATE + 1
      AND v.status IN ('scheduled', 'confirmed', 'rescheduled', 'human_review')
LEFT JOIN customers c ON c.id = v.customer_id
WHERE t.active = TRUE
GROUP BY t.id, t.name, t.skills
ORDER BY t.id;
