-- Deterministic synthetic dataset for Alumnity evidence tests
-- Produces 12,005 users, 120 events, 26,640 registrations, 16,828 check-in logs, 120 audit logs
DO $seed$
DECLARE
    v_admin uuid := '00000000-0000-4000-8000-000000000001';
    v_vol1  uuid := '00000000-0000-4000-8000-000000000002';
    v_vol2  uuid := '00000000-0000-4000-8000-000000000003';
    v_alum1 uuid := '00000000-0000-4000-8000-000000000004';
    v_alum2 uuid := '00000000-0000-4000-8000-000000000005';
    v_vols  uuid[] := ARRAY[v_vol1, v_vol2];
BEGIN
    PERFORM setseed(0.42);

    -- 1. Fixed 5 test accounts (1 admin, 2 volunteers, 2 alumni)
    INSERT INTO auth.users (id, email, raw_user_meta_data, created_at) VALUES
        (v_admin, 'admin@alumnity.test', '{}'::jsonb, '2024-01-01 08:00:00+08'),
        (v_vol1,  'vol1@alumnity.test',  '{}'::jsonb, '2024-01-01 08:05:00+08'),
        (v_vol2,  'vol2@alumnity.test',  '{}'::jsonb, '2024-01-01 08:10:00+08'),
        (v_alum1, 'alum1@alumnity.test', '{}'::jsonb, '2024-01-02 09:00:00+08'),
        (v_alum2, 'alum2@alumnity.test', '{}'::jsonb, '2024-01-02 09:05:00+08');

    INSERT INTO public.users (id, first_name, last_name, email, phone, department, program, batch, role, created_at) VALUES
        (v_admin, 'Admin',      'Tester', 'admin@alumnity.test', '09170000001', 'CEIT', 'BSIT', 2012, 'admin',     '2024-01-01 08:00:00+08'),
        (v_vol1,  'Volunteer1', 'Tester', 'vol1@alumnity.test',  '09170000002', 'CEIT', 'BSIT', 2020, 'volunteer', '2024-01-01 08:05:00+08'),
        (v_vol2,  'Volunteer2', 'Tester', 'vol2@alumnity.test',  '09170000003', 'CBA',  'BSBA', 2021, 'volunteer', '2024-01-01 08:10:00+08'),
        (v_alum1, 'Maria',      'Santos', 'alum1@alumnity.test', '09170000004', 'CEIT', 'BSIT', 2018, 'alumni',    '2024-01-02 09:00:00+08'),
        (v_alum2, 'Jose',       'Reyes',  'alum2@alumnity.test', '09170000005', 'CED',  'BSEd', 2019, 'alumni',    '2024-01-02 09:05:00+08')
    ON CONFLICT (id) DO UPDATE SET
        first_name = EXCLUDED.first_name, last_name = EXCLUDED.last_name, phone = EXCLUDED.phone,
        department = EXCLUDED.department, program = EXCLUDED.program, batch = EXCLUDED.batch,
        role = EXCLUDED.role, created_at = EXCLUDED.created_at;

    -- 2. 12,000 synthetic alumni across 5 departments, 9 programs, batches 2005..2026
    CREATE TEMP TABLE tmp_u ON COMMIT DROP AS
    SELECT
        md5('user-' || g::text)::uuid AS id,
        g,
        (ARRAY['Juan','Maria','Jose','Ana','Mark','Angel','John','Grace','Paolo','Bea',
               'Carlo','Jasmine','Miguel','Kristine','Rafael','Nicole','Daniel','Patricia','Gabriel','Camille'])[1 + floor(random()*20)::int] AS first_name,
        (ARRAY['Santos','Reyes','Cruz','Bautista','Garcia','Mendoza','Torres','Flores',
               'Ramos','Aquino','Castro','Villanueva','Navarro','Domingo','Pascual','Salvador'])[1 + floor(random()*16)::int] AS last_name,
        (ARRAY['CEIT','CEIT','CBA','CBA','CED','CED','CAS','CAS','CCJ'])[1 + (g % 9)] AS department,
        (ARRAY['BSIT','BSCE','BSBA','BSA','BSEd','BEEd','BSPSY','BAPOL','BSCRIM'])[1 + (g % 9)] AS program,
        2005 + (g % 22) AS batch,
        '09' || lpad((100000000 + g)::text, 9, '0') AS phone,
        '2023-06-01 00:00:00+08'::timestamptz + (random() * interval '1050 days') AS created_at
    FROM generate_series(1, 12000) g;

    INSERT INTO auth.users (id, email, created_at)
    SELECT id, 'alumni' || g || '@plv.test', created_at FROM tmp_u;

    INSERT INTO public.users (id, first_name, last_name, email, phone, department, program, batch, role, created_at)
    SELECT id, first_name, last_name, 'alumni' || g || '@plv.test', phone, department, program, batch, 'alumni'::public.user_role, created_at
    FROM tmp_u
    ON CONFLICT (id) DO UPDATE SET
        first_name = EXCLUDED.first_name, last_name = EXCLUDED.last_name, phone = EXCLUDED.phone,
        department = EXCLUDED.department, program = EXCLUDED.program, batch = EXCLUDED.batch,
        role = EXCLUDED.role, created_at = EXCLUDED.created_at;

    -- 3. 120 events (100 closed, 20 listed; 48 free, 24 unlimited)
    INSERT INTO public.events (name, venue, description, event_date, price, capacity, status, created_by, closed_at)
    SELECT
        (ARRAY['Alumni Homecoming','Career Fair','Tech Talk','Batch Reunion','Fun Run','Mentorship Night',
               'Christmas Party','Sports Fest','Pitch Night','Outreach Day','Networking Mixer','Founders Day'])[1 + ((g - 1) % 12)] || ' #' || g,
        (ARRAY['Main Gymnasium','Function Hall','Open Quadrangle','Auditorium','Hotel Ballroom','Covered Court'])[1 + (g % 6)],
        'Synthetic event #' || g,
        '2024-03-10 09:00:00+08'::timestamptz + ((g - 1) * interval '9 days'),
        CASE WHEN (g % 5) IN (0, 1) THEN 0 ELSE (ARRAY[150, 250, 500])[1 + (g % 3)] END::numeric(10,2),
        CASE WHEN (g % 5) = 0 THEN NULL ELSE (ARRAY[50, 100, 200, 500])[1 + (g % 4)] END,
        CASE WHEN g <= 100 THEN 'closed'::public.event_status ELSE 'listed'::public.event_status END,
        v_admin,
        CASE WHEN g <= 100 THEN '2024-03-10 21:00:00+08'::timestamptz + ((g - 1) * interval '9 days') ELSE NULL END
    FROM generate_series(1, 120) g;

    -- 4. 26,640 registrations (including 3 for alum1 and 200 for event 57)
    CREATE TEMP TABLE tmp_regs (
        event_id int,
        user_id uuid,
        attendee_status public.attendee_status,
        payment_status public.payment_status,
        checked_in_at timestamptz,
        payment_collected_by uuid,
        payment_collected_at timestamptz,
        created_at timestamptz
    ) ON COMMIT DROP;

    -- Ensure alum1 has exactly 3 registrations (events 1, 2, 101)
    INSERT INTO tmp_regs
    SELECT e.id, v_alum1,
           CASE WHEN e.status = 'closed' THEN 'checked_in'::public.attendee_status ELSE 'not_checked_in'::public.attendee_status END,
           CASE WHEN coalesce(e.price, 0) = 0 THEN 'free'::public.payment_status
                WHEN e.status = 'closed' THEN 'paid'::public.payment_status
                ELSE 'unpaid'::public.payment_status END,
           CASE WHEN e.status = 'closed' THEN e.event_date + interval '30 minutes' ELSE NULL END,
           CASE WHEN coalesce(e.price, 0) > 0 AND e.status = 'closed' THEN v_vol1 ELSE NULL END,
           CASE WHEN coalesce(e.price, 0) > 0 AND e.status = 'closed' THEN e.event_date + interval '30 minutes' ELSE NULL END,
           e.event_date - interval '5 days'
    FROM public.events e WHERE e.id IN (1, 2, 101);

    -- Ensure event 57 has exactly 200 registrations
    INSERT INTO tmp_regs
    SELECT 57, u.id,
           CASE WHEN u.g <= 180 THEN 'checked_in'::public.attendee_status ELSE 'cancelled'::public.attendee_status END,
           CASE WHEN coalesce(e.price, 0) = 0 THEN 'free'::public.payment_status
                WHEN u.g <= 180 THEN 'paid'::public.payment_status
                ELSE 'unpaid'::public.payment_status END,
           CASE WHEN u.g <= 180 THEN e.event_date + (u.g * interval '30 seconds') ELSE NULL END,
           CASE WHEN coalesce(e.price, 0) > 0 AND u.g <= 180 THEN v_vol1 ELSE NULL END,
           CASE WHEN coalesce(e.price, 0) > 0 AND u.g <= 180 THEN e.event_date + (u.g * interval '30 seconds') ELSE NULL END,
           e.event_date - ((1 + (u.g % 25)) * interval '1 day')
    FROM tmp_u u
    JOIN public.events e ON e.id = 57
    WHERE u.g <= 200;

    -- Ensure event 1 has 100 total registrations (alum1 + 99 others)
    INSERT INTO tmp_regs
    SELECT 1, u.id,
           'checked_in'::public.attendee_status,
           CASE WHEN coalesce(e.price, 0) = 0 THEN 'free'::public.payment_status ELSE 'paid'::public.payment_status END,
           e.event_date + (u.g * interval '20 seconds'),
           CASE WHEN coalesce(e.price, 0) > 0 THEN v_vol1 ELSE NULL END,
           CASE WHEN coalesce(e.price, 0) > 0 THEN e.event_date + (u.g * interval '20 seconds') ELSE NULL END,
           e.event_date - ((1 + (u.g % 20)) * interval '1 day')
    FROM tmp_u u
    JOIN public.events e ON e.id = 1
    WHERE u.g BETWEEN 201 AND 299;

    -- Ensure event 101 (listed) has 100 total registrations (alum1 + 99 others) for finalize_event test
    INSERT INTO tmp_regs
    SELECT 101, u.id,
           'not_checked_in'::public.attendee_status,
           CASE WHEN coalesce(e.price, 0) = 0 THEN 'free'::public.payment_status ELSE 'unpaid'::public.payment_status END,
           NULL, NULL, NULL,
           e.event_date - ((1 + (u.g % 15)) * interval '1 day')
    FROM tmp_u u
    JOIN public.events e ON e.id = 101
    WHERE u.g BETWEEN 301 AND 399;

    -- Fill remaining 26,239 registrations across the other 117 events
    WITH pairs AS (
        SELECT e.id AS event_id, e.event_date, e.status AS ev_status, coalesce(e.price, 0) AS price,
               u.id AS user_id,
               random() AS r1, random() AS r2, random() AS r3
        FROM public.events e
        JOIN tmp_u u ON ((u.g + e.id * 97) % 53) = 0
        WHERE e.id NOT IN (1, 57, 101)
        ORDER BY random()
        LIMIT 26239
    ), calc AS (
        SELECT p.*,
               CASE
                 WHEN p.ev_status = 'closed' THEN
                   CASE WHEN p.r1 < 0.78 THEN 'checked_in'::public.attendee_status
                        WHEN p.r1 < 0.94 THEN 'cancelled'::public.attendee_status
                        ELSE 'not_checked_in'::public.attendee_status END
                 ELSE
                   CASE WHEN p.r1 < 0.88 THEN 'not_checked_in'::public.attendee_status
                        ELSE 'cancelled'::public.attendee_status END
               END AS att
        FROM pairs p
    )
    INSERT INTO tmp_regs
    SELECT c.event_id, c.user_id, c.att,
           CASE WHEN c.price = 0 THEN 'free'::public.payment_status
                WHEN c.att = 'checked_in' THEN 'paid'::public.payment_status
                ELSE 'unpaid'::public.payment_status END,
           CASE WHEN c.att = 'checked_in' THEN c.event_date + (c.r2 * interval '3 hours') ELSE NULL END,
           CASE WHEN c.price > 0 AND c.att = 'checked_in' THEN v_vols[1 + floor(c.r3 * 2)::int] ELSE NULL END,
           CASE WHEN c.price > 0 AND c.att = 'checked_in' THEN c.event_date + (c.r2 * interval '3 hours') ELSE NULL END,
           c.event_date - ((1 + floor(c.r3 * 28)::int) * interval '1 day')
    FROM calc c;

    INSERT INTO public.registrations
        (event_id, user_id, attendee_status, payment_status, checked_in_at, payment_collected_by, payment_collected_at, created_at)
    SELECT event_id, user_id, attendee_status, payment_status, checked_in_at, payment_collected_by, payment_collected_at, created_at
    FROM tmp_regs;

    -- 5. Check-in log: 1 accepted row per checked-in registration + ~3% duplicate scans
    INSERT INTO public.check_in_log
        (client_id, registration_id, event_id, scanned_by, device_id, result, is_offline, device_time)
    SELECT
        gen_random_uuid(), r.id, r.event_id,
        v_vols[1 + (r.id % 2)],
        'scanner-' || (1 + (r.id % 4)),
        'accepted'::public.scan_result,
        (r.id % 10) < 3,
        r.checked_in_at
    FROM public.registrations r
    WHERE r.attendee_status = 'checked_in';

    INSERT INTO public.check_in_log
        (client_id, registration_id, event_id, scanned_by, device_id, result, is_offline, device_time)
    SELECT
        gen_random_uuid(), r.id, r.event_id,
        v_vols[1 + ((r.id + 1) % 2)],
        'scanner-' || (1 + ((r.id + 1) % 4)),
        'duplicate'::public.scan_result,
        true,
        r.checked_in_at + interval '45 seconds'
    FROM public.registrations r
    WHERE r.attendee_status = 'checked_in' AND (r.id % 33) = 0;

    -- 6. Audit log: already populated by events_audit_trg (120 rows on event insert)
    -- 7. Populate analytics.dim_date for 2023-01-01 to 2028-12-31 (2,192 rows)
    INSERT INTO analytics.dim_date (date_key, full_date, year, month, day)
    SELECT to_char(d, 'YYYYMMDD')::int, d::date, extract(year from d)::int, extract(month from d)::int, extract(day from d)::int
    FROM generate_series('2023-01-01'::date, '2028-12-31'::date, '1 day') d
    ON CONFLICT DO NOTHING;

    RAISE NOTICE 'Seed complete.';
END $seed$;
