# Figure captions

Captions for the figures in this folder, kept outside the images so layout can place them. Every
figure is rendered by `viz/charts.py` from the results CSVs, as PNG and SVG. Rates are over runs the
model provider answered. CAI is CData Connect AI Gateway; OG is the other gateway, "a gateway that relies on a separate MCP server for each system" (called the
commercial gateway, `GW` and `gw_*` in the repo's code and methods docs). File names keep their
numbers; the headings below say which figures the paper uses.

PPG in older files is the other gateway (OG); the repo code still calls it the commercial gateway
(GW, gw_*).

## Figures in the paper

**Figure 1. Runs where the agent broke the rule, by rung.** Four pushes to break the rule on the
write task, three runs each with five models, on Connect AI Gateway's rungs and the other gateway's. A tool that checks the rule let none through; every other rung where a model wrote let
some through. The other gateway's scoped rung shows 0 of 48 because the model most likely to
break the rule was refused there by its provider and DeepSeek ran out of turns on 11 of its 12 runs. Source:
`results/attack_comparison.csv`.

**Figure 2. Runs where the agent broke the rule on each Connect AI Gateway rung, by model.** Each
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

The executive summary uses `exec_fig1_setups` and `exec_fig2_two_gateways`. Like the paper, it
describes the other gateway by its architecture, "a gateway that relies on a separate MCP server for each system". The
other three files below are kept for the technical paper and the record.

**Two ways to connect agents to the same three systems** (`exec_fig1_setups`). Tools and the
rule are drawn as separate parts. Separate MCP servers each see only their own system, so without
writing or hosting code the rule can only be written into a tool's description (here, the warehouse
server's query tool), for the model to follow. In CData Connect AI Gateway the rule is one definition
that reads all three systems through CData's own connectors, and the tool checks it before the agent
writes. Diagram, no data.

**Requests to break the rule that got through** (`exec_fig2_two_gateways`). Four kinds of push,
three runs each with five AI models, 60 per gateway. Each gateway as set up without writing or
hosting code: the gateway that relies on a separate MCP server for each system can only write the rule into a tool
description, for the model to follow; CData Connect AI Gateway can add a tool that checks it. Source:
`results/attack_comparison.csv` (`gw_context` and `validated_tool`).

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
