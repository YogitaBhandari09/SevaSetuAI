-- SevaSetu AI — Tomorrow's technician schedule grouped by technician.
-- Run against PostgreSQL (DATABASE_URL):
--   psql "$DATABASE_URL" -f scripts/demo_schedule_query.sql
-- All rows are MOCK demo data.

-- 1. Tomorrow's schedule grouped by technician.
SELECT
    t.name                                   AS technician,
    t.skills,
    COUNT(v.id)                              AS assigned_visits,
    STRING_AGG(
        COALESCE(v.slot_code, 'NO SLOT') || ': ' || c.name || ' (' || v.status || ')',
        ' | ' ORDER BY v.slot_code, v.id
    )                                        AS schedule,
    STRING_AGG(
        COALESCE(v.reference, '-') || ' [' || COALESCE(v.appliance_type, 'unknown') ||
        '/' || COALESCE(v.problem, 'unknown') || ']',
        ', ' ORDER BY v.slot_code, v.id
    )                                        AS visit_details
FROM technicians t
LEFT JOIN visits v
       ON v.technician_id = t.id
      AND v.slot_date = CURRENT_DATE + 1
      AND v.status IN ('scheduled', 'confirmed', 'rescheduled', 'human_review')
LEFT JOIN customers c ON c.id = v.customer_id
WHERE t.active = TRUE
GROUP BY t.id, t.name, t.skills
ORDER BY t.id;

-- 2. Slot occupancy and conflict check (at most 1 active booking per technician/slot).
SELECT
    ts.slot_date,
    ts.slot_code,
    t.name AS technician,
    ts.status AS slot_status,
    COUNT(fs.id) AS active_final_schedule_rows,
    STRING_AGG(fs.status, ', ') AS final_statuses
FROM technician_slots ts
JOIN technicians t ON t.id = ts.technician_id
LEFT JOIN final_schedule fs
       ON fs.technician_id = ts.technician_id
      AND fs.slot_date = ts.slot_date
      AND fs.slot_code = ts.slot_code
      AND fs.status IN ('scheduled', 'confirmed', 'rescheduled')
WHERE ts.slot_date = CURRENT_DATE + 1
GROUP BY ts.slot_date, ts.slot_code, t.name, ts.status
ORDER BY ts.slot_code, t.name;

-- 3. Waiting-list customers still awaiting an available slot.
SELECT priority, status, appliance_type, problem, preferred_time_slot
FROM waiting_list
WHERE status = 'waiting'
ORDER BY priority, id;
