#!/usr/bin/env python3
import json, os, re, statistics, datetime
import psycopg2

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT_DIR = os.path.join(ROOT, "evidence", "performance")
os.makedirs(OUT_DIR, exist_ok=True)

DSN = dict(
    host=os.environ.get("PGHOST", "127.0.0.1"),
    port=int(os.environ.get("PGPORT", "5433")),
    user=os.environ.get("PGUSER", "postgres"),
    password=os.environ.get("PGPASSWORD", "postgres"),
    dbname=os.environ.get("PGDATABASE", "alumnity_test"),
)

def explain_exec_ms(cur, sql):
    cur.execute(f"EXPLAIN (ANALYZE, BUFFERS, COSTS OFF) {sql}")
    lines = [r[0] for r in cur.fetchall()]
    ms = None
    for ln in lines:
        m = re.search(r"Execution Time:\s+([0-9.]+)\s+ms", ln)
        if m:
            ms = float(m.group(1))
    return ms, "\n".join(lines)

def bench(cur, sql, warmups=3, runs=30):
    for _ in range(warmups):
        explain_exec_ms(cur, sql)
    times = []
    plan = ""
    for i in range(runs):
        ms, p = explain_exec_ms(cur, sql)
        times.append(ms)
        if i == runs - 1:
            plan = p
    return round(statistics.median(times), 3), times, plan

def main():
    conn = psycopg2.connect(**DSN)
    conn.autocommit = True
    cur = conn.cursor()

    # Pick an alumni user with several registrations for Q-02
    cur.execute("SELECT user_id FROM public.registrations GROUP BY user_id ORDER BY count(*) DESC LIMIT 1")
    sample_uid = str(cur.fetchone()[0])

    queries = [
        {
            "id": "Q-01",
            "purpose": "Attendee list for one event (event_id = 57)",
            "sql": "SELECT r.id, r.qr_token, u.first_name, u.last_name, r.attendee_status, r.payment_status, r.checked_in_at FROM public.registrations r JOIN public.users u ON u.id = r.user_id WHERE r.event_id = 57",
            "drop_ddl": "DROP INDEX IF EXISTS public.registrations_event_status_idx",
            "create_ddl": "CREATE INDEX registrations_event_status_idx ON public.registrations USING btree (event_id, attendee_status)",
            "restore": True,
        },
        {
            "id": "Q-02",
            "purpose": "My Tickets: one alumni member's registrations, newest first",
            "sql": f"SELECT * FROM public.registrations WHERE user_id = '{sample_uid}' ORDER BY created_at DESC",
            "drop_ddl": "DROP INDEX IF EXISTS public.registrations_user_created_idx",
            "create_ddl": "CREATE INDEX registrations_user_created_idx ON public.registrations USING btree (user_id, created_at DESC)",
            "restore": True,
        },
        {
            "id": "Q-03",
            "purpose": "Check-in history for one event (event_id = 57)",
            "sql": "SELECT * FROM public.check_in_log WHERE event_id = 57",
            "drop_ddl": "DROP INDEX IF EXISTS public.check_in_log_event_idx",
            "create_ddl": "CREATE INDEX check_in_log_event_idx ON public.check_in_log USING btree (event_id)",
            "restore": False,
        },
    ]

    results = []
    plan_txt = [f"=== Alumnity SQL Performance Plans ({datetime.datetime.now(datetime.timezone.utc).isoformat()}) ===\n"]

    for q in queries:
        cur.execute(q["drop_ddl"])
        cur.execute("ANALYZE")
        b_med, b_runs, b_plan = bench(cur, q["sql"])

        cur.execute(q["create_ddl"])
        cur.execute("ANALYZE")
        a_med, a_runs, a_plan = bench(cur, q["sql"])

        if not q["restore"]:
            cur.execute(q["drop_ddl"])

        pct = round(((b_med - a_med) / b_med) * 100.0, 1) if b_med > 0 else 0.0
        results.append({
            "query_id": q["id"],
            "purpose": q["purpose"],
            "sql": q["sql"],
            "index_ddl": q["create_ddl"],
            "before_median_ms": b_med,
            "after_median_ms": a_med,
            "improvement_pct": pct,
            "before_runs_ms": b_runs,
            "after_runs_ms": a_runs,
        })
        plan_txt.append(f"--- {q['id']}: {q['purpose']} ---")
        plan_txt.append(f"SQL: {q['sql']}")
        plan_txt.append(f"Before median: {b_med} ms | After median: {a_med} ms | Improvement: {pct}%")
        plan_txt.append("\n[BEFORE PLAN]\n" + b_plan)
        plan_txt.append("\n[AFTER PLAN]\n" + a_plan + "\n")

    # E-PERF-04: search_users trigram observation
    s_ms, s_plan = explain_exec_ms(cur, "SELECT * FROM public.users WHERE first_name ILIKE '%santos%' OR last_name ILIKE '%santos%' OR email ILIKE '%santos%' LIMIT 25")
    plan_txt.append("--- E-PERF-04: search_users plan (trigram index not used) ---")
    plan_txt.append(f"Execution Time: {s_ms} ms\n{s_plan}\n")

    conn.close()

    with open(os.path.join(OUT_DIR, "perf_results.json"), "w") as f:
        json.dump({"run_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "queries": results, "e_perf_04_search_ms": s_ms}, f, indent=2)
    with open(os.path.join(OUT_DIR, "perf_plans.txt"), "w") as f:
        f.write("\n".join(plan_txt))
    for r in results:
        print(f"{r['query_id']}: {r['before_median_ms']} ms -> {r['after_median_ms']} ms ({r['improvement_pct']}%)")

if __name__ == "__main__":
    main()
