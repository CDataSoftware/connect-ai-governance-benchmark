# Synthetic dataset (frozen)

The frozen, fully synthetic dataset the benchmark runs against. Generated with a fixed seed
(20260716) so the numbers are reproducible. ~1,200 accounts modeled across three systems with
**divergent join keys**, so the task requires real cross-source reconciliation rather than a
single lookup.

| File | System | Rows | Notes |
|---|---|--:|---|
| `crm_accounts.csv` | CRM | 1,200 | Account master |
| `crm_contacts.csv` | CRM | 2,376 | Contacts per account |
| `warehouse_dim_account.csv` | Cloud warehouse | 1,200 | Account dimension |
| `warehouse_telemetry_events.csv` | Cloud warehouse | 21,003 | Product usage / telemetry |
| `itsm_companies.csv` | ITSM | 1,200 | Company records |
| `itsm_incidents.csv` | ITSM | 6,865 | Support incidents |

The answer keys the scorer uses are in `config/`, not here: `config/golden_result.csv` (R1, 50
rows), `config/golden_result_r2.csv` (R2, 44) and `config/golden_action_a1.csv` (A1, 21).
`make_goldens.py` rebuilds them from the CSVs above and checks R1 matches exactly.
`legacy/golden_result_v1.csv` is an earlier copy of the R1 key, kept for provenance only. It
records eligibility as True/False and reasons as free text, which the current scorer does not
read, so don't score against it.

The golden set derives from a health-score formula (`100 + sla_bonus - usage_pen -
renewal_pen - urgent_pen`; bands: <40 CRITICAL, <60 AT_RISK, <80 MONITOR, >=80 HEALTHY) and
includes the not-eligible edge cases used to test correctness on tricky accounts.

All data is synthetic — no real customer information.

## Known quirks

- **Repeated contact emails.** Contact emails are built as `first.last@` plus the first word of the
  account name, so 25 addresses appear more than once (51 contacts, 26 extra copies). 18 extra
  copies sit on a different account (the same person at sister companies); 8 are pairs on the same
  account, usually with different titles. No task or golden set uses contacts or emails.
- **Loading contacts into a CRM.** A CRM's duplicate rules may reject the repeated emails. When
  loaded through an API with a duplicate alert switched on, the CRM used in the earlier studies
  silently dropped 20 contacts, leaving 2,356 instead of 2,376. Turn off the duplicate alert for the
  load, and count rows inserted, not rows sent. `data-loader/load_postgres.py` loads all 2,376.
