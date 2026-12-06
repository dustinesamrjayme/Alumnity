#!/usr/bin/env python3
import json, os, uuid, time, statistics, datetime
from concurrent.futures import ThreadPoolExecutor
import psycopg2

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT_DIR = os.path.join(ROOT, "evidence", "distributed")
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
VOL2_ID  = "00000000-0000-4000-8000-000000000003"

def main():
    conn = psycopg2.connect(**DSN)
    conn.autocommit = True
    cur = conn.cursor()

    # TC-DIST-01: Two-phone offline check-in conflict (phone B scanned 40s earlier; sync A, then B, then replay A)
    cur.execute("SELECT id, event_id FROM public.registrations WHERE attendee_status = 'not_checked_in' AND payment_status = 'unpaid' LIMIT 1")
    reg_id, ev_id = cur.fetchone()
    cid_a = str(uuid.uuid4())
    cid_b = str(uuid.uuid4())
    t_b = "2026-12-06T10:00:00+08:00"
    t_a = "2026-12-06T10:00:40+08:00"

    def run_sync(vol_id, batch):
        c = psycopg2.connect(**DSN)
        with c, c.cursor() as cu:
            cu.execute("SET LOCAL ROLE authenticated")
            cu.execute("SELECT set_config('request.jwt.claims', %s, true)", (json.dumps({"sub": vol_id, "user_role": "volunteer"}),))
            cu.execute("SELECT public.sync_check_ins(%s::jsonb)", (json.dumps(batch),))
            res = cu.fetchone()[0]
        c.close()
        return res

    batch_a = [{"client_id": cid_a, "registration_id": reg_id, "device_time": t_a, "device_id": "phone-A", "is_offline": True}]
    batch_b = [{"client_id": cid_b, "registration_id": reg_id, "device_time": t_b, "device_id": "phone-B", "is_offline": True}]

    res_a1 = run_sync(VOL1_ID, batch_a)
    res_b  = run_sync(VOL2_ID, batch_b)
    res_a2 = run_sync(VOL1_ID, batch_a)  # replay A

    cur.execute("SELECT checked_in_at, payment_status FROM public.registrations WHERE id = %s", (reg_id,))
    final_ts, final_pay = cur.fetchone()
    cur.execute("SELECT device_id, result FROM public.check_in_log WHERE registration_id = %s ORDER BY id", (reg_id,))
    log_rows = cur.fetchall()
    cur.execute("SELECT count(*) FROM public.audit_log WHERE table_name = 'registrations' AND record_id = %s AND action = 'payment_confirmed'", (reg_id,))
    pay_audits = cur.fetchone()[0]

    dist01_pass = (
        len(log_rows) == 2
        and dict(log_rows).get("phone-B") == "accepted"
        and dict(log_rows).get("phone-A") == "duplicate"
        and final_pay == "paid"
        and pay_audits == 1
    )

    # TC-DIST-02: 60 concurrent clients registering for a 50-seat event
    cur.execute("INSERT INTO public.events (name, venue, description, event_date, price, capacity, status, created_by) VALUES ('Concurrency 50', 'Gym', 'Stress test', now() + interval '15 days', 0, 50, 'listed', %s) RETURNING id", (ADMIN_ID,))
    conc_ev_id = cur.fetchone()[0]
    cur.execute("SELECT id FROM public.users WHERE role = 'alumni' LIMIT 60")
    uids = [str(r[0]) for r in cur.fetchall()]

    def try_reg(uid):
        t0 = time.perf_counter()
        c = psycopg2.connect(**DSN)
        status = "ok"
        try:
            with c, c.cursor() as cu:
                cu.execute("SET LOCAL ROLE authenticated")
                cu.execute("SELECT set_config('request.jwt.claims', %s, true)", (json.dumps({"sub": uid, "user_role": "alumni"}),))
                cu.execute("SELECT public.register_for_event(%s)", (conc_ev_id,))
        except psycopg2.Error as e:
            status = f"err:{e.pgcode}"
        finally:
            c.close()
        return status, round((time.perf_counter() - t0) * 1000.0, 2)

    wall0 = time.perf_counter()
    with ThreadPoolExecutor(max_workers=60) as pool:
        outcomes = list(pool.map(try_reg, uids))
    wall_s = round(time.perf_counter() - wall0, 3)

    ok_n = sum(1 for s, _ in outcomes if s == "ok")
    full_n = sum(1 for s, _ in outcomes if s.startswith("err:"))
    latencies = sorted(ms for _, ms in outcomes)
    med_ms = round(statistics.median(latencies), 2)
    p95_ms = round(latencies[int(len(latencies) * 0.95) - 1], 2)

    cur.execute("SELECT count(*) FROM public.registrations WHERE event_id = %s", (conc_ev_id,))
    db_rows = cur.fetchone()[0]
    dist02_pass = (ok_n == 50 and full_n == 10 and db_rows == 50)
    conn.close()

    out = {
        "run_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "TC-DIST-01": {
            "registration_id": reg_id,
            "sync_a_response": res_a1,
            "sync_b_response": res_b,
            "replay_a_response": res_a2,
            "final_checked_in_at": final_ts.isoformat() if final_ts else None,
            "final_payment_status": final_pay,
            "check_in_log_rows": [{"device_id": d, "result": r} for d, r in log_rows],
            "payment_audit_rows": pay_audits,
            "status": "PASS" if dist01_pass else "FAIL",
        },
        "TC-DIST-02": {
            "event_id": conc_ev_id,
            "clients": 60,
            "capacity": 50,
            "succeeded": ok_n,
            "rejected_full": full_n,
            "db_rows_inserted": db_rows,
            "median_ms": med_ms,
            "p95_ms": p95_ms,
            "wall_seconds": wall_s,
            "status": "PASS" if dist02_pass else "FAIL",
        },
    }
    with open(os.path.join(OUT_DIR, "dist_results.json"), "w") as f:
        json.dump(out, f, indent=2)
    print(f"Distributed tests complete: DIST-01={'PASS' if dist01_pass else 'FAIL'}, DIST-02={'PASS' if dist02_pass else 'FAIL'} ({ok_n}/50 ok, {full_n} full, med={med_ms}ms)")

if __name__ == "__main__":
    main()
