#!/usr/bin/env python3
import json, os, time, datetime
import psycopg2

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT_DIR = os.path.join(ROOT, "evidence", "etl")
os.makedirs(OUT_DIR, exist_ok=True)

DSN = dict(
    host=os.environ.get("PGHOST", "127.0.0.1"),
    port=int(os.environ.get("PGPORT", "5433")),
    user=os.environ.get("PGUSER", "postgres"),
    password=os.environ.get("PGPASSWORD", "postgres"),
    dbname=os.environ.get("PGDATABASE", "alumnity_test"),
)

def main():
    conn = psycopg2.connect(**DSN)
    conn.autocommit = True
    cur = conn.cursor()

    # Run 1: Load warehouse via analytics.run_etl()
    t0 = time.perf_counter()
    cur.execute("SELECT analytics.run_etl()")
    run1_s = round(time.perf_counter() - t0, 3)

    # ETL-01: Row counts
    cur.execute("SELECT (SELECT count(*) FROM public.events), (SELECT count(*) FROM public.users), (SELECT count(*) FROM public.registrations)")
    src_ev, src_u, src_r = cur.fetchone()
    cur.execute("SELECT (SELECT count(*) FROM analytics.dim_event), (SELECT count(*) FROM analytics.dim_user), (SELECT count(*) FROM analytics.fact_registration)")
    dw_ev, dw_u, dw_f = cur.fetchone()
    etl01 = (src_ev == dw_ev and src_u == dw_u and src_r == dw_f)

    # ETL-02: Revenue reconciliation (paid, non-cancelled)
    cur.execute("""
        SELECT coalesce(sum(e.price), 0)
        FROM public.registrations r
        JOIN public.events e ON e.id = r.event_id
        WHERE r.payment_status = 'paid' AND r.attendee_status <> 'cancelled'
    """)
    src_rev = float(cur.fetchone()[0])
    cur.execute("SELECT coalesce(sum(amount), 0) FROM analytics.fact_registration")
    dw_rev = float(cur.fetchone()[0])
    etl02 = (abs(src_rev - dw_rev) < 0.01)

    # ETL-03: Duplicates, null keys, orphan date keys
    cur.execute("""
        SELECT
          (SELECT count(*) - count(DISTINCT registration_id) FROM analytics.fact_registration),
          (SELECT count(*) FROM analytics.fact_registration WHERE event_key IS NULL OR user_key IS NULL OR date_key IS NULL),
          (SELECT count(*) FROM analytics.fact_registration f LEFT JOIN analytics.dim_date d ON d.date_key = f.date_key WHERE d.date_key IS NULL)
    """)
    dups, nulls, orphans = cur.fetchone()
    etl03 = (dups == 0 and nulls == 0 and orphans == 0)

    # ETL-04: Repeat run idempotency
    cur.execute("SELECT count(*), md5(string_agg(f::text, '' ORDER BY f.registration_id)) FROM analytics.fact_registration f")
    cnt1, md5_1 = cur.fetchone()
    cur.execute("SELECT analytics.run_etl()")
    cur.execute("SELECT count(*), md5(string_agg(f::text, '' ORDER BY f.registration_id)) FROM analytics.fact_registration f")
    cnt2, md5_2 = cur.fetchone()
    etl04 = (cnt1 == cnt2 and md5_1 == md5_2)

    # ETL-05: Incremental changes (3 inserts + 1 cancellation)
    cur.execute("""
        INSERT INTO public.registrations (event_id, user_id, attendee_status, payment_status)
        SELECT 103, id, 'not_checked_in', 'unpaid'
        FROM public.users
        WHERE role = 'alumni' AND id NOT IN (SELECT user_id FROM public.registrations WHERE event_id = 103)
        LIMIT 3
    """)
    cur.execute("""
        UPDATE public.registrations SET attendee_status = 'cancelled'
        WHERE id = (SELECT id FROM public.registrations WHERE attendee_status = 'not_checked_in' LIMIT 1)
    """)
    cur.execute("SELECT analytics.run_etl()")
    cur.execute("SELECT count(*), count(*) FILTER (WHERE attendee_status = 'cancelled') FROM public.registrations")
    src_r2, src_c2 = cur.fetchone()
    cur.execute("SELECT count(*), count(*) FILTER (WHERE attendee_status = 'cancelled') FROM analytics.fact_registration")
    dw_f2, dw_c2 = cur.fetchone()
    etl05 = (src_r2 == dw_f2 and src_c2 == dw_c2)

    # ETL-06: Compare live dashboard revenue (analytics_trend) vs warehouse fact revenue (get_registration_trend) -> DEF-03
    cur.execute("SELECT set_config('request.jwt.claims', '{\"sub\":\"00000000-0000-4000-8000-000000000001\",\"user_role\":\"admin\"}', false)")
    cur.execute("SELECT coalesce(sum(revenue), 0) FROM public.analytics_trend()")
    live_rev = float(cur.fetchone()[0])
    cur.execute("SELECT coalesce(sum(revenue), 0) FROM public.get_registration_trend()")
    fact_rev = float(cur.fetchone()[0])
    etl06 = (abs(live_rev - fact_rev) < 0.01)

    conn.close()

    out = {
        "run_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "run1_seconds": run1_s,
        "checks": [
            {"id": "ETL-01", "rule": "Row counts equal", "source": [src_ev, src_u, src_r], "warehouse": [dw_ev, dw_u, dw_f], "status": "PASS" if etl01 else "FAIL"},
            {"id": "ETL-02", "rule": "Paid non-cancelled revenue equals SUM(fact.amount)", "source": src_rev, "warehouse": dw_rev, "status": "PASS" if etl02 else "FAIL"},
            {"id": "ETL-03", "rule": "Zero duplicates, nulls, or orphan dates", "dups": dups, "nulls": nulls, "orphans": orphans, "status": "PASS" if etl03 else "FAIL"},
            {"id": "ETL-04", "rule": "Repeat run idempotent", "run1": {"count": cnt1, "md5": md5_1}, "run2": {"count": cnt2, "md5": md5_2}, "status": "PASS" if etl04 else "FAIL"},
            {"id": "ETL-05", "rule": "Changes (3 inserts + 1 cancel) reflected", "source": {"rows": src_r2, "cancelled": src_c2}, "warehouse": {"rows": dw_f2, "cancelled": dw_c2}, "status": "PASS" if etl05 else "FAIL"},
            {"id": "ETL-06", "rule": "Live analytics_trend revenue equals get_registration_trend revenue (DEF-03)", "live_revenue": live_rev, "warehouse_revenue": fact_rev, "status": "PASS" if etl06 else "FAIL"},
        ],
    }
    with open(os.path.join(OUT_DIR, "etl_results.json"), "w") as f:
        json.dump(out, f, indent=2)
    print("ETL tests complete:", [(c["id"], c["status"]) for c in out["checks"]])

if __name__ == "__main__":
    main()
