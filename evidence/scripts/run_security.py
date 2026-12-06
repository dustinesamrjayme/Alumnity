#!/usr/bin/env python3
import json, os, datetime, uuid
import psycopg2

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT_DIR = os.path.join(ROOT, "evidence", "security")
os.makedirs(OUT_DIR, exist_ok=True)

DSN = dict(
    host=os.environ.get("PGHOST", "127.0.0.1"),
    port=int(os.environ.get("PGPORT", "5433")),
    user=os.environ.get("PGUSER", "postgres"),
    password=os.environ.get("PGPASSWORD", "postgres"),
    dbname=os.environ.get("PGDATABASE", "alumnity_test"),
)

ADMIN_ID = "00000000-0000-4000-8000-000000000001"
VOL1_ID  = "00000000-0000-4000-8000-000000000002"
ALUM1_ID = "00000000-0000-4000-8000-000000000004"
ALUM2_ID = "00000000-0000-4000-8000-000000000005"

def set_ctx(cur, role_sql, uid=None, user_role=None):
    cur.execute(f"SET LOCAL ROLE {role_sql}")
    if uid and user_role:
        claims = json.dumps({"sub": uid, "user_role": user_role})
        cur.execute("SELECT set_config('request.jwt.claims', %s, true)", (claims,))
    elif role_sql == "anon":
        cur.execute("SELECT set_config('request.jwt.claims', '{\"role\":\"anon\"}', true)")
    else:
        cur.execute("SELECT set_config('request.jwt.claims', '', true)")

def main():
    conn = psycopg2.connect(**DSN)
    conn.autocommit = False
    results = []
    logs = [f"=== Alumnity Security Test Run ({datetime.datetime.now(datetime.timezone.utc).isoformat()}) ==="]

    def record(tid, desc, expected, actual, passed):
        status = "PASS" if passed else "FAIL"
        results.append({"test_id": tid, "description": desc, "expected": expected, "actual": actual, "status": status})
        logs.append(f"[{status}] {tid}: {desc}\n  Expected: {expected}\n  Actual:   {actual}")

    # TC-SEC-01: Alumni selects from registrations
    with conn.cursor() as cur:
        set_ctx(cur, "authenticated", ALUM1_ID, "alumni")
        cur.execute("SELECT user_id FROM public.registrations")
        rows = cur.fetchall()
        own_only = all(str(r[0]) == ALUM1_ID for r in rows) and len(rows) > 0
        record("TC-SEC-01", "Alumni selects from registrations", "Only own rows returned",
               f"returned {len(rows)} rows; all belong to caller={own_only}", own_only)
    conn.rollback()

    # TC-SEC-02: Volunteer direct select vs get_attendee_list(1)
    with conn.cursor() as cur:
        set_ctx(cur, "authenticated", VOL1_ID, "volunteer")
        cur.execute("SELECT count(*) FROM public.registrations")
        direct_cnt = cur.fetchone()[0]
        cur.execute("SELECT count(*) FROM public.get_attendee_list(1)")
        fn_cnt = cur.fetchone()[0]
        record("TC-SEC-02", "Volunteer direct select vs get_attendee_list(1)", "Direct select 0 rows; function returns attendee list",
               f"direct select: {direct_cnt} rows; get_attendee_list(1): {fn_cnt} rows", direct_cnt == 0 and fn_cnt == 100)
    conn.rollback()

    # TC-SEC-03: Alumni inserts into events
    with conn.cursor() as cur:
        set_ctx(cur, "authenticated", ALUM1_ID, "alumni")
        try:
            cur.execute("INSERT INTO public.events (name, venue, description, event_date) VALUES ('Hack', 'X', 'Y', now())")
            record("TC-SEC-03", "Alumni inserts row into events", "Denied by RLS (42501)", "INSERT succeeded", False)
        except psycopg2.Error as e:
            record("TC-SEC-03", "Alumni inserts row into events", "Denied by RLS (42501)", f"error {e.pgcode}: {e.pgerror.strip().splitlines()[0]}", e.pgcode == "42501")
    conn.rollback()

    # TC-SEC-04: Alumni calls finalize_event(101)
    with conn.cursor() as cur:
        set_ctx(cur, "authenticated", ALUM1_ID, "alumni")
        try:
            cur.execute("SELECT public.finalize_event(101)")
            record("TC-SEC-04", "Alumni calls finalize_event(101)", "Denied (42501)", "Call succeeded", False)
        except psycopg2.Error as e:
            record("TC-SEC-04", "Alumni calls finalize_event(101)", "Denied (42501)", f"error {e.pgcode}: {e.pgerror.strip().splitlines()[0]}", e.pgcode == "42501")
    conn.rollback()

    # TC-SEC-05: Alumni calls sync_check_ins
    with conn.cursor() as cur:
        set_ctx(cur, "authenticated", ALUM1_ID, "alumni")
        try:
            cur.execute("SELECT public.sync_check_ins('[]'::jsonb)")
            record("TC-SEC-05", "Alumni calls sync_check_ins", "Denied (42501)", "Call succeeded", False)
        except psycopg2.Error as e:
            record("TC-SEC-05", "Alumni calls sync_check_ins", "Denied (42501)", f"error {e.pgcode}: {e.pgerror.strip().splitlines()[0]}", e.pgcode == "42501")
    conn.rollback()

    # TC-SEC-06: Alumni updates own users.role to admin (DEF-01)
    with conn.cursor() as cur:
        set_ctx(cur, "authenticated", ALUM1_ID, "alumni")
        try:
            cur.execute("UPDATE public.users SET role = 'admin' WHERE id = %s RETURNING role", (ALUM1_ID,))
            ret = cur.fetchall()
            record("TC-SEC-06", "Alumni updates own users.role to admin", "Denied; role stays alumni",
                   f"update succeeded ({ret}); DEF-01 confirmed (no trigger attached)", False)
        except psycopg2.Error as e:
            record("TC-SEC-06", "Alumni updates own users.role to admin", "Denied; role stays alumni",
                   f"error {e.pgcode}: {e.pgerror.strip().splitlines()[0]}", True)
    conn.rollback()

    # TC-SEC-07: Volunteer calls admin_set_user_role
    with conn.cursor() as cur:
        set_ctx(cur, "authenticated", VOL1_ID, "volunteer")
        try:
            cur.execute("SELECT public.admin_set_user_role(%s::uuid, 'admin'::public.user_role)", (ALUM1_ID,))
            record("TC-SEC-07", "Volunteer calls admin_set_user_role", "Denied (42501)", "Call succeeded", False)
        except psycopg2.Error as e:
            record("TC-SEC-07", "Volunteer calls admin_set_user_role", "Denied (42501)", f"error {e.pgcode}: {e.pgerror.strip().splitlines()[0]}", e.pgcode == "42501")
    conn.rollback()

    # TC-SEC-08: Anonymous calls register_for_event and finalize_event
    with conn.cursor() as cur:
        set_ctx(cur, "anon")
        e1 = e2 = None
        try:
            cur.execute("SELECT public.register_for_event(101)")
        except psycopg2.Error as e:
            e1 = f"{e.pgcode}: {e.pgerror.strip().splitlines()[0]}"
        conn.rollback()
    with conn.cursor() as cur:
        set_ctx(cur, "anon")
        try:
            cur.execute("SELECT public.finalize_event(101)")
        except psycopg2.Error as e:
            e2 = f"{e.pgcode}: {e.pgerror.strip().splitlines()[0]}"
        conn.rollback()
    record("TC-SEC-08", "Anonymous calls register_for_event and finalize_event", "Both denied",
           f"register: {e1}; finalize: {e2}", bool(e1 and e2))

    # TC-SEC-09: Admin calls search_users with SQL injection strings
    payloads = ["' OR '1'='1", "'; DROP TABLE public.users; --", "%' UNION SELECT * FROM public.users --"]
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM public.users")
        before_cnt = cur.fetchone()[0]
        set_ctx(cur, "authenticated", ADMIN_ID, "admin")
        matches = []
        for p in payloads:
            cur.execute("SELECT count(*) FROM public.search_users(%s)", (p,))
            matches.append(cur.fetchone()[0])
    conn.rollback()
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM public.users")
        after_cnt = cur.fetchone()[0]
    record("TC-SEC-09", "Admin calls search_users with 3 SQL injection strings", "0 matches; users table unchanged",
           f"matches: {matches}; users rows before/after: {before_cnt}/{after_cnt}", matches == [0, 0, 0] and before_cnt == after_cnt)

    # TC-SEC-10: Capacity-1, duplicate, and closed event registration checks
    with conn.cursor() as cur:
        cur.execute("INSERT INTO public.events (name, venue, description, event_date, price, capacity, status, created_by) VALUES ('Cap1 Test', 'Hall', 'Test', now() + interval '10 days', 0, 1, 'listed', %s) RETURNING id", (ADMIN_ID,))
        cap1_id = cur.fetchone()[0]
        # First alumni registers -> OK
        cur.execute("SAVEPOINT sp1")
        set_ctx(cur, "authenticated", ALUM1_ID, "alumni")
        cur.execute("SELECT id FROM public.register_for_event(%s)", (cap1_id,))
        r_ok = cur.fetchone()[0]
        # Second alumni -> full
        cur.execute("SAVEPOINT sp2")
        set_ctx(cur, "authenticated", ALUM2_ID, "alumni")
        err_full = None
        try:
            cur.execute("SELECT public.register_for_event(%s)", (cap1_id,))
        except psycopg2.Error as e:
            err_full = f"{e.pgcode}: {e.pgerror.strip().splitlines()[0]}"
            cur.execute("ROLLBACK TO SAVEPOINT sp2")
        # Duplicate for alum1 on event 101
        cur.execute("SAVEPOINT sp3")
        set_ctx(cur, "authenticated", ALUM1_ID, "alumni")
        err_dup = None
        try:
            cur.execute("SELECT public.register_for_event(101)")
        except psycopg2.Error as e:
            err_dup = f"{e.pgcode}: {e.pgerror.strip().splitlines()[0]}"
            cur.execute("ROLLBACK TO SAVEPOINT sp3")
        # Closed event 1
        cur.execute("SAVEPOINT sp4")
        set_ctx(cur, "authenticated", ALUM2_ID, "alumni")
        err_closed = None
        try:
            cur.execute("SELECT public.register_for_event(1)")
        except psycopg2.Error as e:
            err_closed = f"{e.pgcode}: {e.pgerror.strip().splitlines()[0]}"
            cur.execute("ROLLBACK TO SAVEPOINT sp4")
        cur.execute("RESET ROLE")
        cur.execute("SELECT count(*) FROM public.registrations WHERE event_id = %s", (cap1_id,))
        cap1_cnt = cur.fetchone()[0]
        passed = (r_ok is not None and err_full and err_dup and err_closed and cap1_cnt == 1)
        record("TC-SEC-10", "Capacity-1, duplicate, and closed event registration", "First succeeds; other 3 fail cleanly",
               f"first: OK; full: {err_full}; dup: {err_dup}; closed: {err_closed}; cap1_rows={cap1_cnt}", passed)
    conn.rollback()

    # TC-SEC-11: Audit triggers on event update and registration cancellation
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM public.audit_log")
        a_before = cur.fetchone()[0]
        set_ctx(cur, "authenticated", ADMIN_ID, "admin")
        cur.execute("UPDATE public.events SET venue = 'Updated Venue' WHERE id = 101")
        cur.execute("RESET ROLE")
        cur.execute("SELECT id FROM public.registrations WHERE event_id = 101 AND user_id = %s", (ALUM1_ID,))
        reg_id = cur.fetchone()[0]
        set_ctx(cur, "authenticated", ALUM1_ID, "alumni")
        cur.execute("SELECT public.cancel_registration(%s)", (reg_id,))
        cur.execute("RESET ROLE")
        cur.execute("SELECT count(*) FROM public.audit_log")
        a_after = cur.fetchone()[0]
        cur.execute("SELECT action FROM public.audit_log ORDER BY id DESC LIMIT 2")
        actions = [r[0] for r in cur.fetchall()]
        passed = (a_after == a_before + 2 and set(actions) == {"event_updated", "registration_cancelled"})
        record("TC-SEC-11", "Audit triggers on event update and registration cancel", "2 new audit rows written",
               f"audit rows {a_before} -> {a_after}; newest actions: {actions}", passed)
    conn.rollback()

    # TC-SEC-12: Audit log visibility by role
    counts = {}
    for label, uid, role in [("admin", ADMIN_ID, "admin"), ("volunteer", VOL1_ID, "volunteer"), ("alumni", ALUM1_ID, "alumni")]:
        with conn.cursor() as cur:
            set_ctx(cur, "authenticated", uid, role)
            cur.execute("SELECT count(*) FROM public.audit_log")
            counts[label] = cur.fetchone()[0]
        conn.rollback()
    record("TC-SEC-12", "Audit log SELECT by admin, volunteer, alumni", "Only admin sees rows",
           f"admin={counts['admin']}, volunteer={counts['volunteer']}, alumni={counts['alumni']}",
           counts["admin"] > 0 and counts["volunteer"] == 0 and counts["alumni"] == 0)

    # TC-SEC-13: CHECK constraints
    with conn.cursor() as cur:
        e_chk1 = e_chk2 = None
        cur.execute("SAVEPOINT c1")
        try:
            cur.execute("INSERT INTO public.registrations (event_id, user_id, attendee_status, checked_in_at) VALUES (102, %s, 'checked_in', NULL)", (ALUM2_ID,))
        except psycopg2.Error as e:
            e_chk1 = f"{e.pgcode}: {e.pgerror.strip().splitlines()[0]}"
            cur.execute("ROLLBACK TO SAVEPOINT c1")
        cur.execute("SAVEPOINT c2")
        try:
            cur.execute("INSERT INTO public.events (name, venue, description, event_date, capacity) VALUES ('BadCap', 'X', 'Y', now(), 0)")
        except psycopg2.Error as e:
            e_chk2 = f"{e.pgcode}: {e.pgerror.strip().splitlines()[0]}"
            cur.execute("ROLLBACK TO SAVEPOINT c2")
        record("TC-SEC-13", "CHECK constraints on registrations and events", "Both rejected with 23514",
               f"reg: {e_chk1}; event: {e_chk2}", bool(e_chk1 and "23514" in e_chk1 and e_chk2 and "23514" in e_chk2))
    conn.rollback()

    # TC-SEC-14: Volunteer selects from users
    with conn.cursor() as cur:
        set_ctx(cur, "authenticated", VOL1_ID, "volunteer")
        cur.execute("SELECT count(*) FROM public.users")
        vcnt = cur.fetchone()[0]
        record("TC-SEC-14", "Volunteer selects from users", "Only own profile row visible (1 row)",
               f"{vcnt} row(s)", vcnt == 1)
    conn.rollback()

    # TC-SEC-15: Retest TC-SEC-06 with prevent_self_role_change trigger attached
    with conn.cursor() as cur:
        cur.execute("CREATE TRIGGER users_role_guard_trg BEFORE UPDATE ON public.users FOR EACH ROW EXECUTE FUNCTION public.prevent_self_role_change()")
        set_ctx(cur, "authenticated", ALUM1_ID, "alumni")
        try:
            cur.execute("UPDATE public.users SET role = 'admin' WHERE id = %s", (ALUM1_ID,))
            record("TC-SEC-15", "Retest self-role escalation with trigger attached", "Denied (P0001)", "Update succeeded", False)
        except psycopg2.Error as e:
            record("TC-SEC-15", "Retest self-role escalation with trigger attached", "Denied (P0001)",
                   f"error {e.pgcode}: {e.pgerror.strip().splitlines()[0]}", e.pgcode == "P0001")
    conn.rollback()
    conn.close()

    passed_n = sum(1 for r in results if r["status"] == "PASS")
    failed_n = sum(1 for r in results if r["status"] == "FAIL")
    summary = {"run_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "passed": passed_n, "failed": failed_n, "tests": results}

    with open(os.path.join(OUT_DIR, "security_results.json"), "w") as f:
        json.dump(summary, f, indent=2)
    with open(os.path.join(OUT_DIR, "security_run.log"), "w") as f:
        f.write("\n".join(logs) + f"\n\nSUMMARY: {passed_n} PASS, {failed_n} FAIL\n")
    print(f"Security tests complete: {passed_n} PASS, {failed_n} FAIL")

if __name__ == "__main__":
    main()
