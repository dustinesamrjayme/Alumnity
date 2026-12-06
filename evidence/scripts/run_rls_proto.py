#!/usr/bin/env python3
import json, os, re, statistics, datetime
import psycopg2

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT_DIR = os.path.join(ROOT, "evidence", "emerging")
os.makedirs(OUT_DIR, exist_ok=True)

DSN = dict(
    host=os.environ.get("PGHOST", "127.0.0.1"),
    port=int(os.environ.get("PGPORT", "5433")),
    user=os.environ.get("PGUSER", "postgres"),
    password=os.environ.get("PGPASSWORD", "postgres"),
    dbname=os.environ.get("PGDATABASE", "alumnity_test"),
)

ADMIN_ID = "00000000-0000-4000-8000-000000000001"
ALUM1_ID = "00000000-0000-4000-8000-000000000004"

def exec_ms(cur, sql):
    cur.execute(f"EXPLAIN (ANALYZE, COSTS OFF) {sql}")
    for (ln,) in cur.fetchall():
        m = re.search(r"Execution Time:\s+([0-9.]+)\s+ms", ln)
        if m:
            return float(m.group(1))
    return None

def measure(conn, sql, as_rls=False, uid=None, role=None, warmups=3, runs=30):
    times = []
    for i in range(warmups + runs):
        with conn.cursor() as cur:
            if as_rls:
                cur.execute("SET LOCAL ROLE authenticated")
                cur.execute("SELECT set_config('request.jwt.claims', %s, true)", (json.dumps({"sub": uid, "user_role": role}),))
            ms = exec_ms(cur, sql)
            if i >= warmups:
                times.append(ms)
        conn.rollback()
    return round(statistics.median(times), 3), times

def main():
    conn = psycopg2.connect(**DSN)
    conn.autocommit = False

    q_p01 = f"SELECT * FROM public.registrations WHERE user_id = '{ALUM1_ID}' ORDER BY created_at DESC"
    q_p02 = "SELECT count(*) FROM public.registrations"

    p01_base, p01_base_runs = measure(conn, q_p01, as_rls=False)
    p01_rls,  p01_rls_runs  = measure(conn, q_p01, as_rls=True, uid=ALUM1_ID, role="alumni")

    p02_base, p02_base_runs = measure(conn, q_p02, as_rls=False)
    p02_rls,  p02_rls_runs  = measure(conn, q_p02, as_rls=True, uid=ADMIN_ID, role="admin")
    conn.close()

    p01_ov = round(((p01_rls - p01_base) / p01_base) * 100.0, 1) if p01_base > 0 else 0.0
    p02_ov = round(((p02_rls - p02_base) / p02_base) * 100.0, 1) if p02_base > 0 else 0.0

    out = {
        "run_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "trials_per_query": 30,
        "P-01": {
            "description": "My Tickets for one alumni user",
            "baseline_median_ms": p01_base,
            "rls_median_ms": p01_rls,
            "overhead_pct": p01_ov,
            "baseline_runs_ms": p01_base_runs,
            "rls_runs_ms": p01_rls_runs,
        },
        "P-02": {
            "description": "Count of all registrations as admin",
            "baseline_median_ms": p02_base,
            "rls_median_ms": p02_rls,
            "overhead_pct": p02_ov,
            "baseline_runs_ms": p02_base_runs,
            "rls_runs_ms": p02_rls_runs,
        },
    }
    with open(os.path.join(OUT_DIR, "rls_proto_results.json"), "w") as f:
        json.dump(out, f, indent=2)
    print(f"RLS prototype complete: P-01 {p01_base}->{p01_rls}ms ({p01_ov}%), P-02 {p02_base}->{p02_rls}ms ({p02_ov}%)")

if __name__ == "__main__":
    main()
