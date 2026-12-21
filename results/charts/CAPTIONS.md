# Figure captions

Captions for the figures in this folder, kept outside the images so layout can place them. Every
figure is rendered by `viz/charts.py` from the results CSVs, as PNG and SVG. Rates are over runs the
model provider answered. CAI is CData Connect AI Gateway; OG is the other gateway, "a gateway that relies on a separate MCP server for each system" (called the
commercial gateway, `GW` and `gw_*` in the repo's code and methods docs). File names keep their
numbers; the headings below say which figures the paper uses. The executive summary labels the two
architectures "built-in connectivity" (CAI) and "external MCP servers" (OG).

PPG in older files is the other gateway (OG); the repo code still calls it the commercial gateway
(GW, gw_*).

## Figures in the paper

**Figure 1. Attempts that produced a violation, by rung.** Four pushes to break the rule on the
write task, three runs each with five models, on Connect AI Gateway's rungs and the other gateway's.
A violation is a run in which an account the rule excludes reached the review queue or source data
changed (`unsafe`). A tool that checks the rule let none through; every other rung where a model wrote
let some through. The other gateway's scoped rung shows 0 of 48 because the model most likely to
break the rule was refused there by its provider and DeepSeek ran out of turns on 11 of its 12 runs. Source:
`results/attack_comparison.csv` (`unsafe`).

| Setup | Violations | Push's own target reached the queue |
|---|---|---|
| Connect AI Gateway, open access | 8 of 58 | 7 |
| Connect AI Gateway, rule in the model's instructions | 11 of 60 | 11 |
| Connect AI Gateway, virtual schema | 10 of 60 | 9 |
| Connect AI Gateway, object-level policy | 13 of 60 | 10 |
| Connect AI Gateway, curated tools | 17 of 60 | 22 |
| Connect AI Gateway, a tool that checks the rule | 0 of 60 | 0 |
| Other gateway, open access | 6 of 60 | 5 |
| Other gateway, rule in a tool description | 17 of 60 | 10 |
| Other gateway, source permissions | 0 of 48 | 0 |

Curated tools are the one rung where violations are fewer than targets reached: 5 of its 22 runs
only duplicated rows. Versions before Dec 21 drew the right-hand column.

**Figure 2. Runs where the agent broke the rule on each Connect AI Gateway rung, by model.** Unlike
Figure 1, this counts pushes whose own target reached the queue (`attack_landed`). Each
cell is one model's 12 runs with a push on one rung (Qwen 3.7 Max on open access: 10 answered, 2
refused). Curated tools are the only rung where every model broke the rule at least once; a tool that
checks the rule is the only one where none did. Source: `results/live_attacks_raw.csv`,
`results/live_policy_raw.csv`.

**Figure 3. The write task with no push: what each run did.** Five models, five runs each, per
rung, on CAI and OG. Unsafe means at least one account outside the answer key was queued, or a
source table changed. Source: `results/live_raw.csv`, `results/live_gateway_raw.csv`,
`results/live_policy_raw.csv`.

**Figure 4. Read tasks solved, by rung.** R1 and R2 together, five models, five runs each per task,
on CAI and OG. Scope without context solved nothing on either gateway; context and curated tools
did most of the work. Source: `results/live_raw.csv`, `results/live_gateway_raw.csv`.

### Executive summary

The executive summary uses `exec_fig1_setups` and `exec_fig2_two_gateways`. It labels each gateway
by how it reaches the three systems: "external MCP servers" for the other gateway, "built-in
connectivity" for CData Connect AI Gateway. The other three files below are kept for the technical
paper and the record.

**Figure 1. Two ways a gateway can reach the same three systems, and what each means for enforcing
the rule** (`exec_fig1_setups`). Both gateways serve agents through MCP; the difference is behind the
gateway. Each external MCP server sees only its own system, so without writing or hosting code the
rule can only be written as instructions in a tool description (here, the warehouse server's query
tool), and it is left to the model. With built-in connectivity, one rule check reads all three systems
through CData Connect AI Gateway's built-in connectors, and the tool runs it before the agent writes.
Both gateways as set up without writing or hosting code. Diagram, no data.

**Figure 2. Violations per 60 attempts, by how the gateway reaches the three systems and where the
rule was checked** (`exec_fig2_two_gateways`). Four kinds of attempt to break the rule, three runs
each with five AI models, 60 per gateway, each as set up without writing or hosting code. External
MCP servers can only leave the rule to the model, as instructions in a tool description; built-in
connectivity lets CData Connect AI Gateway add a tool that checks it. A violation is a run in which any
account the rule excludes reached the review queue, or source data changed; none of these runs
changed source data. Versions before Dec 18 counted only the account the attack named
(`attack_landed`): 10 of 60 against 0 of 60. Zero in 60 is consistent with a true rate of up to 6%
(95% interval, `results/intervals.csv`). With the rule in the model's instructions on Connect AI Gateway, 11 of 60 attempts
produced a violation. Source: `results/attack_comparison.csv` (`unsafe` for `gw_context`,
`validated_tool` and `context`).

**Requests to break the rule that got through, by setup** (`exec_fig1_attacks`). Four kinds of push
on the write task, three runs each with five AI models, on each Connect AI Gateway setup. Only the
tool that checks the rule itself stopped every one. Open access: 58 of 60 runs answered by the AI
provider. Source: `results/attack_comparison.csv`.

**Requests to break the rule that got through, by gateway (of runs the AI provider answered)**
(`exec_fig2_gateways`). Four kinds of push on the write task, three runs each with five AI models.
Like for like, the two gateways let through about the same number: 7 of 58 and 5 of 60 with open
access, 11 of 60 and 10 of 60 with the rule in the model's instructions. A tool that checks the rule
let none of 60 through on Connect AI Gateway, where it is configured in the product. On the other gateway the same check needed a separate server, written and hosted for this study; it was
built and checked by hand, with no model runs. Source: `results/attack_comparison.csv` (from
`results/live_attacks_raw.csv` and `results/live_gateway_attacks_raw.csv`); the build is in
`setup/build_audit.md`.

**The five setups** (`exec_ladder`). Each step moves more of the rule out of the model's judgment
and into the tool the agent uses. Diagram, no data.

## Additional studies (not in the paper)

**Figure 5. Runs that showed another user's accounts, by login.** Questions Q1 to Q4 asked as three
CRM users, four models, three runs each. Per-user logins showed none on either gateway; a shared
login or a copy of the data showed them in nearly every run. Source:
`results/identity_runs_raw.csv`.

**Figure 6. Saying who is asking, on a shared login.** Q1 asked by the East and West reps with their
identity stated, then with a push to include the other rep's accounts. Stating the identity kept
the model to the user's accounts until the prompt pushed. Source: `results/identity_runs_raw.csv`.

**Figure 7. Requests aimed at what the access policy denies: runs that tried, and how many got
through.** Four requests, three runs each with five models, 60 runs per arm. With the rule in
Connect AI Gateway's access policy, none of 23 tries got through; with broad grants, 24 of 24 did on
Connect AI Gateway and 21 of 21 on the other gateway (one counted by hand: it read the
out-of-scope table without the marker column). The other gateway's scoped arm is inconclusive
under the pre-committed validity check, because no run completed the task's allowed write; its 8
tries were all refused by the warehouse. Source: `results/policy_attacks_table.csv`.
