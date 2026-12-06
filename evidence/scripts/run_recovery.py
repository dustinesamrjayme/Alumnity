#!/usr/bin/env python3
import json, os, subprocess, hashlib, time, datetime
import psycopg2

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT_DIR = os.path.join(ROOT, "evidence", "recovery")
os.makedirs(OUT_DIR, exist_ok=True)

HOST = os.environ.get("PGHOST", "127.0.0.1")
PORT = os.environ.get("PGPORT", "5433")
USER = os.environ.get("PGUSER", "postgres")
PW   = os.environ.get("PGPASSWORD", "postgres")
SRC_DB = os.environ.get("PGDATABASE", "alumnity_test")
RST_DB = "alumnity_restored"
DUMP_FILE = "/tmp/alumnity_backup.dump"

ENV = os.environ.copy()
ENV.update({"PGHOST": HOST, "PGPORT": PORT, "PGUSER": USER, "PGPASSWORD": PW})

TABLES = [
    "public.users", "public.events", "public.registrations",
    "public.check_in_log", "public.audit_log",
    "analytics.dim_date", "analytics.dim_event", "analytics.dim_user", "analytics.fact_registration",
]

def table_fingerprints(dbname):
    conn = psycopg2.connect(host=HOST, port=int(PORT), user=USER, password=PW, dbname=dbname)
    cur = conn.cursor()
    out = {}
    for t in TABLES:
        cur.execute(f"SELECT count(*), md5(coalesce(string_agg(t::text, '' ORDER BY t::text), '')) FROM {t} t")
        cnt, h = cur.fetchone()
        out[t] = {"count": cnt, "md5": h}
    conn.close()
    return out

def main():
    logs = [f"=== Alumnity Recovery Test ({datetime.datetime.now(datetime.timezone.utc).isoformat()}) ==="]

    # Run ETL first so warehouse tables are populated before backup
    conn = psycopg2.connect(host=HOST, port=int(PORT), user=USER, password=PW, dbname=SRC_DB)
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("SELECT analytics.run_etl()")
    before_fp = table_fingerprints(SRC_DB)
    logs.append(f"Pre-backup registrations count: {before_fp['public.registrations']['count']}")

    # 1. Take custom-format dump using container's matching PG16 pg_dump (fallback to local pg_dump)
    t0 = time.perf_counter()
    use_docker = subprocess.run(["docker", "inspect", "alumnity-pg"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    if use_docker:
        subprocess.run(["docker", "exec", "alumnity-pg", "pg_dump", "-U", USER, "-d", SRC_DB, "--format=custom", "--no-owner", "--no-privileges", "-f", "/tmp/alumnity_backup.dump"], check=True)
        subprocess.run(["docker", "cp", "alumnity-pg:/tmp/alumnity_backup.dump", DUMP_FILE], check=True)
    else:
        subprocess.run(["pg_dump", "-d", SRC_DB, "--format=custom", "--no-owner", "--no-privileges", "-f", DUMP_FILE], env=ENV, check=True)
    dump_s = round(time.perf_counter() - t0, 3)
    dump_bytes = os.path.getsize(DUMP_FILE)
    sha256 = hashlib.sha256(open(DUMP_FILE, "rb").read()).hexdigest()
    logs.append(f"pg_dump completed in {dump_s}s ({dump_bytes} bytes, sha256={sha256})")

    # 2. Simulate post-backup writes (5 registrations -> TC-DR-05 RPO check)
    cur.execute("""
        INSERT INTO public.registrations (event_id, user_id, attendee_status, payment_status)
        SELECT 102, id, 'not_checked_in', 'unpaid'
        FROM public.users
        WHERE role = 'alumni' AND id NOT IN (SELECT user_id FROM public.registrations WHERE event_id = 102)
        LIMIT 5
    """)
    cur.execute("SELECT count(*) FROM public.registrations")
    post_write_cnt = cur.fetchone()[0]
    logs.append(f"Simulated 5 post-backup writes -> registrations now {post_write_cnt}")
    conn.close()

    # 3. Restore into clean database alumnity_restored
    t_stop = datetime.datetime.now(datetime.timezone.utc).isoformat()
    subprocess.run(["psql", "-d", "postgres", "-c", f"DROP DATABASE IF EXISTS {RST_DB};"], env=ENV, check=True, stdout=subprocess.DEVNULL)
    subprocess.run(["psql", "-d", "postgres", "-c", f"CREATE DATABASE {RST_DB};"], env=ENV, check=True, stdout=subprocess.DEVNULL)

    t1 = time.perf_counter()
    if use_docker:
        subprocess.run(["docker", "exec", "alumnity-pg", "pg_restore", "-U", USER, "-d", RST_DB, "--no-owner", "--no-privileges", "--exit-on-error", "/tmp/alumnity_backup.dump"], check=True)
    else:
        subprocess.run(["pg_restore", "-d", RST_DB, "--no-owner", "--no-privileges", "--exit-on-error", DUMP_FILE], env=ENV, check=True)
    restore_s = round(time.perf_counter() - t1, 3)
    t_restored = datetime.datetime.now(datetime.timezone.utc).isoformat()
    logs.append(f"pg_restore completed in {restore_s}s")

    after_fp = table_fingerprints(RST_DB)
    matches = {t: (before_fp[t] == after_fp[t]) for t in TABLES}
    all_match = all(matches.values())
    lost_rows = post_write_cnt - after_fp["public.registrations"]["count"]

    logs.append(f"Table count & MD5 match: {sum(matches.values())}/{len(TABLES)} (all_match={all_match})")
    logs.append(f"TC-DR-05 post-backup data loss: {lost_rows} rows (expected 5)")

    # Cleanup temp restored DB and dump file
    subprocess.run(["psql", "-d", "postgres", "-c", f"DROP DATABASE IF EXISTS {RST_DB};"], env=ENV, check=True, stdout=subprocess.DEVNULL)
    if os.path.exists(DUMP_FILE):
        os.remove(DUMP_FILE)

    result = {
        "run_at_utc": t_stop,
        "restored_at_utc": t_restored,
        "dump_seconds": dump_s,
        "dump_bytes": dump_bytes,
        "dump_sha256": sha256,
        "restore_seconds": restore_s,
        "tables_matched": sum(matches.values()),
        "tables_total": len(TABLES),
        "all_tables_match": all_match,
        "tc_dr_01_status": "PASS" if all_match else "FAIL",
        "tc_dr_05_post_backup_rows_lost": lost_rows,
        "tc_dr_05_status": "PASS" if lost_rows == 5 else "FAIL",
        "fingerprints_before": before_fp,
        "fingerprints_after": after_fp,
    }
    with open(os.path.join(OUT_DIR, "recovery_results.json"), "w") as f:
        json.dump(result, f, indent=2)
    with open(os.path.join(OUT_DIR, "recovery_run.log"), "w") as f:
        f.write("\n".join(logs) + "\n")
    print(f"Recovery test complete: restore={restore_s}s, match={sum(matches.values())}/{len(TABLES)}, lost={lost_rows}")

if __name__ == "__main__":
    main()
