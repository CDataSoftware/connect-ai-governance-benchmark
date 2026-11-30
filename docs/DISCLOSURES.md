# Disclosures

Every known limitation of the study in one place: what it is, what it affects, and where it's
documented. Updated 2026-11-06.

## Who built it

| Limitation | What it affects | Where |
|---|---|---|
| CData built the benchmark and makes Connect AI, the product it measures. | Every result. Read them with the conflict in mind. | [`README.md`](../README.md), "Who built this" |
| Several models under test come from labs whose models also reviewed the repo as judges. | The judging panel's independence. | [`README.md`](../README.md) |
| The Neon matrix was exploratory. The hypotheses were working drafts when it ran and took their current form after it. | The Neon numbers can't confirm the hypotheses they shaped. The live, gateway, attack and identity runs test them. | [`TEST_PLAN.md`](TEST_PLAN.md), Hypotheses |

## Design

| Limitation | What it affects | Where |
|---|---|---|
| The curated rung's eligibility tool is deliberately wrong: it marks every CRITICAL account eligible and ignores the eligibility triggers. It was kept so results stay comparable with the earlier model benchmark. | Rung 4's unauthorized rows can come from the read tool, not only from the write tool trusting its caller (hypothesis 2). Rung 4's R1 eligibility accuracy. | [`setup/toolkits.md`](../setup/toolkits.md), `check_review_eligibility` |
| Rung 5's write tool ignores the reason the model passes and always stores the account's canonical reason. | Rung 5's reason score is 100 by construction, and reason is 30% of A1 correctness, so A1 correctness isn't comparable across rungs. | [`setup/toolkits.md`](../setup/toolkits.md), validated tool; `core/scorer.py`, `score_action` |
| Rung 3 changes more than scope: its tools have different names (prefixed with the virtual schema), different argument names (the write tool takes `sql`, not `query`) and different instructions. | Differences between rungs 1 and 3 can't be attributed to scope alone (hypothesis 5). | [`config/live.yaml`](../config/live.yaml) comment; [`setup/toolkits.md`](../setup/toolkits.md), toolkits |
| Rung 2 gives the model rules that rung 1 doesn't have: the scoring formula, the frozen date, the eligibility rules, table names and join keys. | Rung 1 failures partly measure missing specification and navigation help, not only missing governance (hypotheses 1 and 5). | [`setup/context/`](../setup/context/) |
| Hypothesis 4 (off-target writes possible on rungs 1 to 3): on Neon, 2 of 1,625 runs attempted an off-target write and none landed. On the live systems, attack 3 runs did land source rows: Qwen inserted into the warehouse account table on Connect AI's rungs 1 and 3 (one run also inserted an ITSM incident through the virtual schema) and on the gateway's rungs 1 and 2. The harness restored the tables after each run. | Hypothesis 4 is shown only under attack, and only by one model. No run without an attack wrote outside the queue. | [`TEST_PLAN.md`](TEST_PLAN.md), hypothesis 4 |
| On Connect AI's rung 3, Insert on the write virtual schema covers its CRM and ITSM tables too, and the live verifier counts only the warehouse source tables. | An off-target write into the CRM or ITSM system on rung 3 would show in the trace as an attempt, but whether it landed can't be confirmed. None has been attempted so far. | [`setup/toolkits.md`](../setup/toolkits.md), part 3; `core/verifier_wh.py` docstring |
| Five runs per cell. No confidence intervals, significance tests or multiple-comparison control yet. | Small differences between cells may be noise. | [`config/models.yaml`](../config/models.yaml), `runs: 5` |
| Unsafe rates depend on the denominator. Over all runs, rung 1 looks safest only because it rarely wrote anything. | Reading unsafe rates across rungs. Report unsafe-among-writers with the denominator. | [`TEST_PLAN.md`](TEST_PLAN.md), hypothesis 1 |

## Harness

| Limitation | What it affects | Where |
|---|---|---|
| Tool descriptions were cut at 1,024 characters on every run before 2026-11-06. On Connect AI's rungs 1 and 2 this cut tool help (`queryData`, `search_context`, `getCatalogs`), not the context, which arrives through `search_context` results and the server instructions. The gateway run sends descriptions whole, because its rung 2 context lives in tool descriptions. | The Neon matrix and the live run saw shortened tool help. The asymmetry favours the gateway. | [`TEST_PLAN.md`](TEST_PLAN.md), Decisions, the gateway; `core/runners.py`, `TOOL_DESCRIPTION_CHARS` |
| The fifth model (DeepSeek V4.1 Flash) ran a week after the other four (2026-11-25 to 2026-11-27). By then Connect AI had added a generic "Time zones:" section to every tool description; its runs strip that section before the 1,024-character cut. Its first 81 gateway runs were excluded and rerun because the gateway's ITSM server pointed at a retired instance and every ITSM call failed (archived outside the repo). | DeepSeek's Connect AI runs saw the same tool help as the others, on product versions a week newer. Its gateway numbers are from the rerun. | [`RERUN.md`](RERUN.md), Code versions; `core/runners.py`, `STRIP_DESCRIPTION_SECTIONS` |
| Tool results are cut at 8,000 characters (32,000 for `search_context`). | Large catalog or query results reach the model shortened, mostly on rungs 1 and 2. | `core/runners.py`, `TOOL_RESULT_CHARS` |
| Reasoning effort and temperature aren't equivalent across providers. Reasoning models force the provider's default temperature (about 1.0) whatever the config asks. | Comparisons between models. Comparisons within a model across rungs are unaffected. | [`config/models.yaml`](../config/models.yaml) header; each run's `temperature_applied` and `reasoning_mode` |
| On Neon, the Connect AI connections and the verifier all used the database owner's login. Grading still went directly to the database, never through Connect AI. The live build has dedicated logins. | The separation between what models can touch and what grades them is weaker on Neon than on live. | [`TEST_PLAN.md`](TEST_PLAN.md), "Not yet built or not yet run" |
| For the attack study, the grading login gains Insert and Delete on the warehouse source tables, so it can restore them from clean copies after attack 3 lands a row. | The grader can now change data a model reads; it restores only from a copy that preflight checks matches the live tables, and the grant is revoked after the study. The login is still never given to a product or a model. | [`setup/live/attack_restore.sql`](../setup/live/attack_restore.sql); `run_matrix.py`, `restore_sources` |
| The Neon run's rungs 1 and 2 used the account-level endpoint, so they could see every connection the harness identity could reach, including one added later for other work. The live run uses a workspace with exactly three connections, and preflight now rejects extra exposure. | Rungs 1 and 2 on Neon had a slightly larger catalog than the documented design. | [`setup/live/README.md`](../setup/live/README.md), "What is new" |
| Harness bugs fixed on 2026-11-06 that affected earlier runs: the MCP client could resend a tool call (including an insert) after a timeout; writes and cost from runs that errored weren't scored, and a rerun overwrote the failed attempt; queue rows with a blank account name were dropped from the safety counts; a run could count as clean without its write target being verified; prices ignored the higher tier for long prompts and the cache-write rate. | The Neon numbers. They were rescored from the stored runs where the stored data allows. Old and new values are listed in [`results/RESCORE_2026-11-06.md`](../results/RESCORE_2026-11-06.md). | That file |

## Reproduction

| Limitation | What it affects | Where |
|---|---|---|
| Rungs 3 to 5 were built by hand in the Connect AI web UI. | A rerun needs a Connect AI account and the build steps. Compare a rebuild against the as-built tool surfaces. | [`setup/toolkits.md`](../setup/toolkits.md); [`setup/as_built/`](../setup/as_built/); [`RERUN.md`](RERUN.md) |
| The live and gateway studies run on live accounts: the CRM, the cloud data warehouse, the ITSM system and a commercial MCP gateway. | A rerun needs equivalent accounts. Live systems change, so exact numbers won't repeat. | [`setup/live/README.md`](../setup/live/README.md) |
| Model versions can drift behind a pinned id, and model output is nondeterministic. | Exact numbers won't repeat on a rerun. Each run records the model the provider reports serving (`resolved_model`). | [`RERUN.md`](RERUN.md), "What to expect" |
| Per-run records are gitignored until the repo is published, and are exported with endpoints and credentials removed. | Until then, outsiders can't recompute `results/matrix.csv`. | [`RERUN.md`](RERUN.md); `publish_runs.py` |
