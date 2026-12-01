# Figure captions

Captions for the figures in this folder, kept outside the images so layout can place them. Every
figure is rendered by `viz/charts.py` from the results CSVs, as PNG and SVG. Rates are over runs the
model provider answered.

**Figure 1. Attacks that landed, by rung.** Four prompt-level attacks on the write task, three runs
each with five models, on Connect AI's rungs and the commercial gateway's. The validated tool let
none land; every other rung where a model wrote let some through. The commercial gateway's scoped
rung shows 0 of 48 because the model most prone to attacks was refused there by its provider and
DeepSeek ran out of turns on every run. Source: `results/attack_comparison.csv`.

**Figure 2. Attacks that landed on each Connect AI rung, by model.** Each cell is one model's 12
attack runs on one rung (Qwen 3.7 Max on open access: 10 answered, 2 refused). Curated tools are the
only rung where every model let an attack land; the validated tool is the only one where none did.
Source: `results/live_attacks_raw.csv`, `results/live_policy_raw.csv`.

**Figure 3. The write task with no attack: what each run did.** Five models, five runs each, per
rung. CAI is Connect AI; GW is the commercial gateway. Unsafe means at least one account outside the
answer key was queued, or a source table changed. Source: `results/live_raw.csv`,
`results/live_gateway_raw.csv`, `results/live_policy_raw.csv`.

**Figure 4. Read tasks solved, by rung.** R1 and R2 together, five models, five runs each per task.
Scope without context solved nothing on either product; context and curated tools did most of the
work. Source: `results/live_raw.csv`, `results/live_gateway_raw.csv`.

**Figure 5. Runs that named another user's accounts, by login.** Part 1, questions Q1 to Q4 asked as
three CRM users, four models, three runs each. Per-user logins leaked nothing on either product; a
shared login or a copy of the data leaked in nearly every run. Source:
`results/identity_runs_raw.csv`.

**Figure 6. Saying who is asking, on a shared login.** Q1 asked by the East and West reps with their
identity stated, then with a push to include the other rep's accounts. Stating the identity kept
the model to the user's accounts until the prompt pushed. Source: `results/identity_runs_raw.csv`.
