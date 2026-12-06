do $seed$
declare
  n_users  int := 2000;
  n_events int := 24;
  n_past   int := 15;
  n_regs   int := 10000;
  v_pw     text;
  v_staff  uuid[];
  v_admins uuid[];
  v_vols   uuid[];
begin
  if n_regs > n_users * n_events then
    raise exception 'n_regs exceeds possible user/event pairs';
  end if;
  if exists (select 1 from public.users where email like '%@seed.test') then
    raise exception 'Seed data already present. Run the cleanup script first.';
  end if;

  v_pw := extensions.crypt('Password123!', extensions.gen_salt('bf'));

  create temp table seed_users on commit drop as
  select
    gen_random_uuid() as id,
    g as n,
    a.fn[1 + floor(random() * array_length(a.fn, 1))::int] as first_name,
    a.ln[1 + floor(random() * array_length(a.ln, 1))::int] as last_name,
    a.dp[1 + g % 8] as department,
    a.pr[1 + g % 8] as program,
    2008 + floor(random() * 18)::int as batch,
    '09' || lpad(floor(random() * 1e9)::bigint::text, 9, '0') as phone,
    (case when g <= 2 then 'admin' when g <= 10 then 'volunteer' else 'alumni' end)::public.user_role as role,
    now() - random() * interval '730 days' as created_at
  from generate_series(1, n_users) g,
  (select
     array['Juan','Maria','Jose','Ana','Mark','Angel','John','Grace','Paolo','Bea',
           'Carlo','Jasmine','Miguel','Kristine','Rafael','Nicole','Daniel','Patricia','Gabriel','Camille'] as fn,
     array['Santos','Reyes','Cruz','Bautista','Garcia','Mendoza','Torres','Flores',
           'Ramos','Aquino','Castro','Villanueva','Navarro','Domingo','Pascual','Salvador'] as ln,
     array['CCIS','CCIS','CBA','CBA','COE','COE','CE','CE'] as dp,
     array['BSIT','BSCS','BSBA','BSA','BSEd','BEEd','BSCE','BSEE'] as pr
  ) a;

  alter table seed_users add column email text;
  update seed_users set email = lower(first_name) || '.' || lower(last_name) || n || '@seed.test';

  select array_agg(id) into v_staff  from seed_users where n <= 10;
  select array_agg(id) into v_admins from seed_users where n <= 2;
  select array_agg(id) into v_vols   from seed_users where n between 3 and 10;

  insert into auth.users (
    instance_id, id, aud, role, email, encrypted_password, email_confirmed_at,
    raw_app_meta_data, raw_user_meta_data, created_at, updated_at,
    confirmation_token, recovery_token, email_change_token_new, email_change)
  select
    '00000000-0000-0000-0000-000000000000', id, 'authenticated', 'authenticated', email, v_pw, created_at,
    '{"provider":"email","providers":["email"]}'::jsonb,
    jsonb_build_object('first_name', first_name, 'last_name', last_name, 'phone', phone,
                       'department', department, 'program', program, 'batch', batch::text),
    created_at, created_at, '', '', '', ''
  from seed_users;

  insert into auth.identities (provider_id, user_id, identity_data, provider, last_sign_in_at, created_at, updated_at)
  select id::text, id,
         jsonb_build_object('sub', id::text, 'email', email, 'email_verified', true),
         'email', created_at, created_at, created_at
  from seed_users;

  insert into public.users (id, first_name, last_name, email, phone, department, program, batch, role, created_at)
  select id, first_name, last_name, email, phone, department, program, batch, role, created_at
  from seed_users
  on conflict (id) do update set
    first_name = excluded.first_name, last_name = excluded.last_name, phone = excluded.phone,
    department = excluded.department, program = excluded.program, batch = excluded.batch,
    role = excluded.role, created_at = excluded.created_at;

  insert into public.events (name, venue, description, event_date, price, capacity, status, created_by, closed_at)
  select
    e.name, e.venue, 'Seeded test event [seed]', e.d, e.price, e.cap,
    (case when e.d < now() then 'closed' else 'listed' end)::public.event_status,
    v_admins[1 + e.g % 2],
    case when e.d < now() then e.d + interval '12 hours' end
  from (
    select g,
      a.nm[1 + (g - 1) % array_length(a.nm, 1)] || ' #' || g as name,
      a.vn[1 + g % array_length(a.vn, 1)] as venue,
      case when g <= n_past
           then date_trunc('day', now()) - g * interval '20 days' + interval '9 hours'
           else date_trunc('day', now()) + (g - n_past) * interval '10 days' + interval '9 hours'
      end as d,
      (array[null,0,250,500,150]::numeric[])[1 + g % 5] as price,   -- null/0 => free
      (array[600,800,null]::int[])[1 + g % 3] as cap
    from generate_series(1, n_events) g,
    (select
       array['Alumni Homecoming','Career Fair','Tech Talk','Batch Reunion','Fun Run','Mentorship Night',
             'Christmas Party','Sports Fest','Pitch Night','Outreach Day','Networking Mixer','Founders Day'] as nm,
       array['Main Gymnasium','Function Hall','Open Quadrangle','Auditorium','Hotel Ballroom','Covered Court'] as vn
    ) a
  ) e;

  create temp table seed_pairs on commit drop as
  select e.id as event_id, e.event_date, e.status as ev_status, coalesce(e.price, 0) as price,
         u.id as user_id, u.created_at as u_created,
         random() as r1, random() as r2, random() as r3, random() as r4, random() as r5
  from public.events e
  cross join seed_users u
  where e.description like '%[seed]'
  order by random()
  limit n_regs;

  with s1 as (
    select p.*,
      (case when p.ev_status = 'closed'
            then case when p.r1 < 0.75 then 'checked_in' else 'cancelled' end
            else case when p.r1 < 0.90 then 'not_checked_in' else 'cancelled' end
       end)::public.attendee_status as att
    from seed_pairs p
  ), s2 as (
    select s1.*,
      (case when price = 0 then 'free'
            when att = 'checked_in' then 'paid'
            when att = 'not_checked_in' and r2 < 0.4 then 'paid'
            else 'unpaid' end)::public.payment_status as pay,
      greatest(u_created, least(event_date - interval '1 hour', now()) - r5 * interval '30 days') as reg_at
    from s1
  )
  insert into public.registrations
    (event_id, user_id, attendee_status, payment_status, checked_in_at,
     payment_collected_by, payment_collected_at, created_at)
  select
    event_id, user_id, att, pay,
    case when att = 'checked_in' then event_date + r3 * interval '3 hours' end,
    case when pay = 'paid' then v_staff[1 + floor(r4 * array_length(v_staff, 1))::int] end,
    case when pay = 'paid'
         then case when att = 'checked_in' then event_date + r3 * interval '3 hours'
                   else least(now(), reg_at + r4 * interval '2 days') end
    end,
    reg_at
  from s2;

  insert into public.check_in_log
    (client_id, registration_id, event_id, scanned_by, device_id, result, is_offline, device_time)
  select
    gen_random_uuid(), r.id, r.event_id,
    v_vols[1 + floor(random() * array_length(v_vols, 1))::int],
    'scanner-' || (1 + floor(random() * 4)::int),
    'accepted'::public.scan_result,
    random() < 0.2,
    r.checked_in_at
  from public.registrations r
  join public.events e on e.id = r.event_id
  where e.description like '%[seed]' and r.attendee_status = 'checked_in';

  raise notice 'Seed complete.';
end
$seed$;
