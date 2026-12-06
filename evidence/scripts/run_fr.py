#!/usr/bin/env python3
import json, os, uuid, datetime
import psycopg2

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT_DIR = os.path.join(ROOT, "evidence", "functional")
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

def main():
    conn = psycopg2.connect(**DSN)
    conn.autocommit = False
    tests = []

    # TC-FR-01: Sign-up trigger creates alumni profile in public.users
    new_uid = str(uuid.uuid4())
    meta = json.dumps({
        "first_name": "Elena", "last_name": "Cruz", "phone": "09171112222",
        "department": "CEIT", "program": "BSIT", "batch": "2024"
    })
    with conn.cursor() as cur:
        cur.execute("INSERT INTO auth.users (id, email, raw_user_meta_data) VALUES (%s, %s, %s::jsonb)", (new_uid, f"elena.{new_uid[:8]}@plv.test", meta))
        cur.execute("SELECT role, department, batch FROM public.users WHERE id = %s", (new_uid,))
        row = cur.fetchone()
        fr01_pass = (row is not None and row[0] == "alumni" and row[1] == "CEIT" and row[2] == 2024)
        tests.append({"test_id": "TC-FR-01", "requirement": "FR-01", "actual": f"role={row[0]}, department={row[1]}, batch={row[2]}" if row else "missing", "status": "PASS" if fr01_pass else "FAIL"})

        # TC-FR-02: custom_access_token_hook returns user_role claim for alumni and admin
        cur.execute("SELECT public.custom_access_token_hook(%s::jsonb)", (json.dumps({"user_id": new_uid, "claims": {}}),))
        alum_claims = cur.fetchone()[0]
        cur.execute("SELECT public.custom_access_token_hook(%s::jsonb)", (json.dumps({"user_id": ADMIN_ID, "claims": {}}),))
        admin_claims = cur.fetchone()[0]
        r_alum = alum_claims.get("claims", {}).get("user_role")
        r_adm = admin_claims.get("claims", {}).get("user_role")
        fr02_pass = (r_alum == "alumni" and r_adm == "admin")
        tests.append({"test_id": "TC-FR-02", "requirement": "FR-02", "actual": f"new_user={r_alum}, admin={r_adm}", "status": "PASS" if fr02_pass else "FAIL"})
    conn.rollback()

    # TC-FR-11: finalize_event cancels all not_checked_in attendees and closes event 101
    with conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM public.registrations WHERE event_id = 101 AND attendee_status = 'not_checked_in'")
        before_nci = cur.fetchone()[0]
        cur.execute("SET LOCAL ROLE authenticated")
        cur.execute("SELECT set_config('request.jwt.claims', %s, true)", (json.dumps({"sub": VOL1_ID, "user_role": "volunteer"}),))
        cur.execute("SELECT public.finalize_event(101)")
        cancelled = cur.fetchone()[0]
        cur.execute("RESET ROLE")
        cur.execute("SELECT status FROM public.events WHERE id = 101")
        ev_status = cur.fetchone()[0]
        fr11_pass = (cancelled == before_nci and ev_status == "closed")
        tests.append({"test_id": "TC-FR-11", "requirement": "FR-11", "actual": f"{cancelled} cancelled of {before_nci}; status={ev_status}", "status": "PASS" if fr11_pass else "FAIL"})
    conn.rollback()
    conn.close()

    with open(os.path.join(OUT_DIR, "fr_results.json"), "w") as f:
        json.dump({"run_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "tests": tests}, f, indent=2)
    print("Functional DB tests complete:", [(t["test_id"], t["status"]) for t in tests])

if __name__ == "__main__":
    main()
