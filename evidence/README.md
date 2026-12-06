# Alumnity — Evidence Package

Matches **Appendix F (Evidence Index)** and **Appendix A7** of the final technical report. All automated test logs were generated against a local PostgreSQL 16.13 replica of `schema.sql` (12,005 users, 120 events, 26,640 registrations) and `vitest`.

## Contents
- `architecture/`: `fig1_architecture.png` (`E-ARCH-01`)
- `database/`: `fig2_erd.png`, `fig8_star_schema.png`, `schema.sql`, `migration.sql`, `seed.sql` (`E-DB-01`)
- `scripts/`: `reset_db.sh`, `sql/00_shim.sql`, `sql/10_seed.sql` (`E-DB-02`), `run_security.py`, `run_perf.py`, `run_recovery.py`, `run_dist.py`, `run_etl.py`, `run_fr.py`, `run_rls_proto.py`
- `security/`: `security_results.json`, `security_run.log` (`E-SEC-01`–`E-SEC-15`: 14 PASS, 1 FAIL confirming `DEF-01`)
- `performance/`: `perf_plans.txt`, `perf_results.json` (`E-PERF-01`–`E-PERF-04`)
- `recovery/`: `recovery_run.log`, `recovery_results.json`, `supabase-backup.yml`, `fig6_recovery_topology.png` (`E-DR-01`, `E-DR-02`)
- `distributed/`: `dist_results.json`, `fig7_deployment.png` (`E-DIST-01`, `E-DIST-02`)
- `etl/`: `etl_results.json` (`E-ETL-01`: `ETL-01`–`ETL-05` PASS, `ETL-06` FAIL confirming `DEF-03`)
- `nosql/`: `nosql_results.json`, `storage.test.ts` (`E-NOSQL-01`: 6/6 vitest tests PASS)
- `emerging/`: `rls_proto_results.json` (`E-TECH-01`)
- `functional/`: `fr_results.json` (`E-FR-01`: `TC-FR-01`, `TC-FR-02`, `TC-FR-11` PASS)
- `app/`:
  - `E-APP-01/` (Account: login, sign-up, profile): `login.jpg`, `signup.jpg`, `profile.png`
  - `E-APP-02/` (Alumni events & one-tap registration): `events_list.png`, `event_details_register.png`
  - `E-APP-03/` (My Tickets & QR PNG download): `my_tickets.png`, `qr_ticket_download.png`
  - `E-APP-04/` (Admin event management): `fig4_admin_events.png`, `admin_events_table.png`
  - `E-APP-05/` (Admin dashboard & BI charts): `fig5_reporting_view.png`, `fig9_system_dashboard.png`, `fig9_bi_charts.png`, `admin_quick_actions.png`
  - `E-APP-06/` (Attendee lists & CSV export): `attendees_list.png`, `csv_export.jpg`
  - `E-APP-07/` (Volunteer scanner & manual check-in): `scanner_manual_lookup.png`
  - `E-APP-08/` (Offline cache & Sync Status): `sync_status.png`
  - `E-APP-09/` (Ticket email — `README.txt` noting Not implemented in MVP)
  - Root figures: `fig3_sequence.png`, `fig4_admin_events.png`, `fig5_reporting_view.png`, `fig9_system_dashboard.png` (`E-BI-01`)
