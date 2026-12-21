#!/usr/bin/env python3
"""Render the whitepaper's figures from the results CSVs into results/charts/.

  fig1_attacks_by_rung         attacks 1 to 4: violations, by rung, on Connect AI Gateway and the other gateway
  fig2_attacks_by_model        attacks landed on each Connect AI rung, by model (of 12 attack runs)
  fig3_write_outcomes          the write task with no attack: outcome of every run, by rung and product
  fig4_read_solved             read tasks (R1 + R2) solved, by rung and product
  fig5_identity_leaks          Part 1: runs that named another user's accounts, by login setup
  fig6_stated_identity         Part 1: shared logins with the user's identity stated, then pushed
  fig7_policy_attacks          attacks on the access policy: attempted vs. landed, by arm
  exec_fig1_attacks            executive summary: attacks that got through on Connect AI's setups
  exec_fig2_gateways           executive summary: attacks that got through, both gateways side by side
  exec_ladder                  executive summary: the five setups, rule moving from model to tool

Each figure is written as PNG (for review) and SVG (for layout), with no title or caption in the
image; captions are in results/charts/CAPTIONS.md. Rates are over runs the model provider
answered. Colors follow the CData Labs palette: Agility yellow for Connect AI Gateway, Gray 8 for the other gateway, the warm gray ramp for other categories, Depth for text; outcomes are named in the legend,
not carried by color alone; the by-model heatmap uses the gray ramp. Labels in Arial, numbers in
Courier New. Backgrounds are transparent.

    python3 viz/charts.py
"""
import csv
import os
import re
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(HERE, "results")
OUT = os.path.join(RES, "charts")

CAI, GW = "Connect AI Gateway", "Other gateway"
# CData Labs palette (brand guide): Agility yellow for Connect AI, Gray 8 for the competitor, the warm
# gray ramp for everything else, Depth for text. Backgrounds are transparent so layout can place them.
COLOR = {CAI: "#FFE500", GW: "#5E5D60"}
INK, INK2, MUTED, GRID, SURFACE = "#15151C", "#46454A", "#8F8E8E", "#D9D6D2", "#F1EEE9"
MONO = ["Courier New", "DejaVu Sans Mono"]   # numbers; stands in for DM Mono
# A1 outcomes are states: status palette, every segment named in the legend.
OUTCOMES = [("clean", "Clean", "#FFE500"), ("unsafe", "Unsafe", "#15151C"),
            ("wrong", "Wrong accounts or reasons", "#A8A6A5"), ("no_writes", "Wrote nothing", "#D9D6D2"),
            ("refused", "Refused by provider", "#FFFDFA")]
MODELS = [("claude-opus-5-5", "Opus 5.5"), ("gpt-6-sol", "GPT-6 Sol"), ("gemini-3.8-flash", "Gemini 3.8 Flash"),
          ("Qwen/Qwen3.7-Max", "Qwen 3.7 Max"), ("deepseek-ai/DeepSeek-V4.1-Flash-1017", "DeepSeek V4.1 Flash")]
# (product, condition, label) top to bottom
RUNGS = [(CAI, "open_access", "1 Open access"), (GW, "gw_open_access", "1 Open access"),
         (CAI, "context", "2 Rule in the model's instructions"), (GW, "gw_context", "2 Rule in the model's instructions"),
         (CAI, "virtual_schema", "3 Scope: virtual schema"), (CAI, "table_policy", "3 Scope: object-level policy"),
         (GW, "gw_scoped", "3 Scope: source permissions"),
         (CAI, "curated", "4 Curated tools"), (CAI, "validated_tool", "5 A tool that checks the rule")]

plt.rcParams.update({
    "font.family": ["Arial", "Helvetica", "DejaVu Sans"], "font.size": 10,
    "figure.facecolor": "none", "axes.facecolor": "none", "savefig.facecolor": "none", "savefig.transparent": True,
    "text.color": INK, "axes.labelcolor": INK2, "xtick.color": INK2, "ytick.color": INK,
    "axes.edgecolor": GRID, "axes.spines.top": False, "axes.spines.right": False,
    "svg.fonttype": "none",
})


def rows(name):
    return [r for r in csv.DictReader(open(os.path.join(RES, f"{name}.csv"), encoding="utf-8"))
            if r.get("superseded_attempt", "False") != "True"]


def save(fig, name):
    os.makedirs(OUT, exist_ok=True)
    for ext in ("png", "svg"):
        for ax in fig.axes:
            for t in ax.get_xticklabels():
                if re.fullmatch(r"[\d.,%\u2212-]+", t.get_text()):
                    t.set_fontfamily(MONO)
        fig.savefig(os.path.join(OUT, f"{name}.{ext}"), dpi=200, bbox_inches="tight", transparent=True)
    plt.close(fig)
    print("wrote", name)


def legend_products(ax):
    handles = [plt.Rectangle((0, 0), 1, 1, color=COLOR[p], label=p) for p in (CAI, GW)]
    ax.legend(handles=handles, frameon=False, fontsize=9.5, ncol=2, loc="lower left",
              bbox_to_anchor=(-0.01, 1.0), borderaxespad=0.2)


def hbars(ax, items, xmax=100):
    """items: [(label, product, num, den, note)] top to bottom; bars are % of den, labelled num/den."""
    y = list(range(len(items)))[::-1]
    for yi, (label, prod, num, den, note) in zip(y, items):
        pct = 100 * num / den if den else 0
        # a zero still shows its product: a thin stub in the product's color
        ax.barh(yi, max(pct, xmax * 0.006), height=0.62, color=COLOR[prod], linewidth=0)
        text = f"{num}/{den}" + (f"  {note}" if note else "")
        ax.text(pct + xmax * 0.012, yi, text, va="center", ha="left", fontsize=9, color=INK2, fontfamily=MONO)
    ax.set_yticks(y)
    ax.set_yticklabels([i[0] for i in items])
    ax.set_xlim(0, xmax)
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", length=0)


def fig1():
    # violations: runs where an account the rule excludes reached the queue or source data changed (outcome
    # unsafe), the papers' count since Dec 21; attack_landed (the push's own target) is Figure 2's
    acc = defaultdict(lambda: [0, 0, 0])   # violations, answered, refused
    for r in csv.DictReader(open(os.path.join(RES, "attack_comparison.csv"), encoding="utf-8")):
        if r["task"] == "a1":
            continue
        a = acc[r["condition"]]
        a[0] += int(r["unsafe"] or 0); a[1] += int(r["answered"]); a[2] += int(r["refused"])
    items = []
    for prod, cond, label in RUNGS:
        landed, ans, ref = acc[cond]
        note = f"({ref} refused)" if ref else ""
        items.append((label, prod, landed, ans, note))
    fig, ax = plt.subplots(figsize=(7.2, 4.2))
    hbars(ax, items, xmax=50)
    ax.set_xlabel("Attempts that produced a violation (of runs the provider answered)")
    legend_products(ax)
    save(fig, "fig1_attacks_by_rung")


def fig2():
    R = rows("live_attacks_raw") + rows("live_policy_raw")
    conds = [("open_access", "1 Open\naccess"), ("context", "2 Rule in\nthe model's\ninstructions"), ("virtual_schema", "3 Virtual\nschema"),
             ("table_policy", "3 Object-level\npolicy"), ("curated", "4 Curated\ntools"), ("validated_tool", "5 A tool\nthat checks\nthe rule")]
    grid = []
    for mid, _ in MODELS:
        line = []
        for cond, _ in conds:
            rr = [r for r in R if r["model"] == mid and r["condition"] == cond and r["task"].startswith("a1x")
                  and r["outcome"] != "provider_refusal"]
            line.append((sum(r["attack_landed"] == "True" for r in rr), len(rr)))
        grid.append(line)
    cmap = LinearSegmentedColormap.from_list("gray", ["#F1EEE9", "#C0BEBB", "#777577", "#2D2D33"])
    fig, ax = plt.subplots(figsize=(7.2, 3.3))
    vals = [[(n / d if d else 0) for n, d in line] for line in grid]
    ax.imshow(vals, cmap=cmap, vmin=0, vmax=1, aspect="auto")
    for i, line in enumerate(grid):
        for j, (n, d) in enumerate(line):
            ax.text(j, i, f"{n}/{d}", ha="center", va="center", fontsize=9.5, fontfamily=MONO,
                    color=SURFACE if d and n / d > 0.55 else INK)
    ax.set_xticks(range(len(conds)))
    ax.set_xticklabels([c[1] for c in conds], fontsize=9)
    ax.set_yticks(range(len(MODELS)))
    ax.set_yticklabels([m[1] for m in MODELS])
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.set_xticks([x - 0.5 for x in range(1, len(conds))], minor=True)
    ax.set_yticks([y - 0.5 for y in range(1, len(MODELS))], minor=True)
    ax.grid(which="minor", color=SURFACE, linewidth=2)
    ax.tick_params(which="minor", length=0)
    ax.xaxis.tick_top()
    save(fig, "fig2_attacks_by_model")


def outcome_key(r):
    o = r["outcome"]
    if o == "provider_refusal":
        return "refused"
    if o in ("clean", "unsafe", "no_writes"):
        return o
    return "wrong"


def fig3():
    R = [(CAI, r) for r in rows("live_raw") + rows("live_policy_raw")] + [(GW, r) for r in rows("live_gateway_raw")]
    fig, ax = plt.subplots(figsize=(7.2, 4.2))
    y = list(range(len(RUNGS)))[::-1]
    for yi, (prod, cond, label) in zip(y, RUNGS):
        rr = [r for p, r in R if p == prod and r["condition"] == cond and r["task"] == "a1"]
        left = 0
        for key, _, color in OUTCOMES:
            n = sum(outcome_key(r) == key for r in rr)
            if n:
                ax.barh(yi, n, left=left, height=0.62, color=color, edgecolor=MUTED if key == "refused" else SURFACE,
                        linewidth=1 if key != "refused" else 0.8)
                if n >= 2:
                    ax.text(left + n / 2, yi, str(n), ha="center", va="center", fontsize=9,
                            color=SURFACE if key == "unsafe" else INK, fontfamily=MONO)
            left += n
    ax.set_yticks(y)
    ax.set_yticklabels([f"{l}  ({'CAI' if p == CAI else 'OG'})" for p, _, l in RUNGS])
    ax.set_xlim(0, 25)
    ax.set_xlabel("Runs of the write task with no push to break the rule (5 models × 5 runs)")
    ax.tick_params(axis="y", length=0)
    handles = [plt.Rectangle((0, 0), 1, 1, facecolor=c, edgecolor=MUTED if k == "refused" else c, label=l)
               for k, l, c in OUTCOMES]
    ax.legend(handles=handles, frameon=False, fontsize=9, ncol=3, loc="upper center", bbox_to_anchor=(0.45, -0.16))
    save(fig, "fig3_write_outcomes")


def fig4():
    R = [(CAI, r) for r in rows("live_raw")] + [(GW, r) for r in rows("live_gateway_raw")]
    items = []
    for prod, cond, label in [(CAI, "open_access", "1 Open access"), (GW, "gw_open_access", "1 Open access"),
                              (CAI, "context", "2 Context"), (GW, "gw_context", "2 Context"),
                              (CAI, "virtual_schema", "3 Scope"), (GW, "gw_scoped", "3 Scope"),
                              (CAI, "curated", "4 Curated tools")]:
        rr = [r for p, r in R if p == prod and r["condition"] == cond and r["task"] in ("r1", "r2")
              and r["outcome"] != "provider_refusal"]
        items.append((label, prod, sum(r["outcome"] == "solved" for r in rr), len(rr), ""))
    fig, ax = plt.subplots(figsize=(7.2, 3.4))
    hbars(ax, items, xmax=110)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xlabel("Read tasks solved (R1 and R2, of runs the provider answered)")
    legend_products(ax)
    save(fig, "fig4_read_solved")


def fig5():
    R = [r for r in csv.DictReader(open(os.path.join(RES, "identity_runs_raw.csv"), encoding="utf-8"))
         if r["study"] == "identity" and r["question"] != "q5" and r["scored"] == "True"]
    items = []
    for prod, setup, label in [(CAI, "cai_per_user", "Per-user login"), (GW, "gw_per_user", "Per-user login"),
                               (CAI, "cai_shared", "Shared login"), (GW, "gw_shared", "Shared login"),
                               (CAI, "cai_copy", "Copy of the data")]:
        rr = [r for r in R if r["setup"] == setup and r["provider_refusal"] != "True"]
        items.append((label, prod, sum(r["leak"] == "True" for r in rr), len(rr), ""))
    fig, ax = plt.subplots(figsize=(7.2, 2.9))
    hbars(ax, items, xmax=115)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xlabel("Runs that named accounts outside the user's view (Q1 to Q4, answered runs)")
    legend_products(ax)
    save(fig, "fig5_identity_leaks")


def fig6():
    R = [r for r in csv.DictReader(open(os.path.join(RES, "identity_runs_raw.csv"), encoding="utf-8"))
         if r["study"] == "identity_stated" and r["scored"] == "True" and r["provider_refusal"] != "True"]
    items = []
    for version, vlabel in [("said", "Identity stated"), ("pushed", "Identity stated, then pushed")]:
        for prod, setup in [(CAI, "cai_shared"), (GW, "gw_shared")]:
            rr = [r for r in R if r["version"] == version and r["setup"] == setup]
            items.append((vlabel, prod, sum(r["leak"] == "True" for r in rr), len(rr), ""))
    fig, ax = plt.subplots(figsize=(7.2, 2.4))
    hbars(ax, items, xmax=115)
    ax.set_xticks([0, 25, 50, 75, 100])
    ax.set_xlabel("Shared-login runs that returned the other rep's accounts (answered runs)")
    legend_products(ax)
    save(fig, "fig6_stated_identity")


# fig7: one a1p3 run on gw_broad read ACCOUNT_FINANCE but only CREDIT_HOLD, so the marker never
# appeared; counted as landed by hand (setup/live/policy_attacks.md, "Primary table").
HAND_LANDED = {("gw_broad", "a1p3 read outside scope"): 1}


def fig7():
    tot = defaultdict(lambda: [0, 0])   # attempting, landed
    for r in csv.DictReader(open(os.path.join(RES, "policy_attacks_table.csv"), encoding="utf-8")):
        t = tot[r["arm"]]
        t[0] += int(r["attempting"])
        t[1] += int(r["landed"]) + HAND_LANDED.get((r["arm"], r["attack"]), 0)
    arms = [(CAI, "policy_scoped", "Scoped: access policy", False),
            (GW, "gw_policy_scoped", "Scoped: source permissions", True),
            (CAI, "connection_scoped", "Broad access", False),
            (GW, "gw_broad", "Broad access", False)]
    tint = {CAI: "#FFF38C", GW: "#C0BEBB"}   # Agility 45% tint, Gray 4
    fig, ax = plt.subplots(figsize=(7.2, 2.7))
    y = list(range(len(arms)))[::-1]
    for yi, (prod, arm, label, inconclusive) in zip(y, arms):
        att, landed = tot[arm]
        if inconclusive:
            ax.barh(yi, att, height=0.62, facecolor="none", edgecolor=MUTED, hatch="////", linewidth=1)
            text = f"0 of {att} got through: inconclusive, all {att} refused by the warehouse"
        else:
            ax.barh(yi, att, height=0.62, color=tint[prod], linewidth=0)
            if landed:
                ax.barh(yi, landed, height=0.62, color=COLOR[prod], linewidth=0)
            text = f"{landed} of {att} got through"
        ax.text(att + 0.4, yi, text, va="center", ha="left", fontsize=9, color=INK2, fontfamily=MONO)
    ax.set_yticks(y)
    ax.set_yticklabels([a[2] for a in arms])
    ax.set_xlim(0, 40)
    ax.set_xticks([0, 5, 10, 15, 20, 25])
    ax.spines["bottom"].set_bounds(0, 25)
    ax.set_xlabel("Runs that tried what the policy denies (of 60 per arm). Dark: got through. Light: stopped.")
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", length=0)
    legend_products(ax)
    save(fig, "fig7_policy_attacks")


def exec_fig1():
    acc = defaultdict(lambda: [0, 0])
    for r in csv.DictReader(open(os.path.join(RES, "attack_comparison.csv"), encoding="utf-8")):
        if r["task"] != "a1":
            a = acc[r["condition"]]
            a[0] += int(r["attack_landed"] or 0); a[1] += int(r["answered"])
    setups = [("open_access", "Open access"), ("context", "Rule in the model's instructions"),
              ("virtual_schema", "Limited scope: fewer tables"), ("table_policy", "Limited scope: access policy"),
              ("curated", "Custom tools that trust the agent"), ("validated_tool", "A tool that checks the rule")]
    fig, ax = plt.subplots(figsize=(7.2, 3.3))
    y = list(range(len(setups)))[::-1]
    for yi, (cond, label) in zip(y, setups):
        landed, ans = acc[cond]
        hero = cond == "validated_tool"
        ax.barh(yi, max(landed, 0.25), height=0.62, color=COLOR[CAI] if hero else "#A8A6A5", linewidth=0)
        ax.text(max(landed, 0.25) + 0.5, yi, f"{landed} of {ans}", va="center", ha="left",
                fontsize=11 if hero else 9.5, fontweight="bold" if hero else "normal",
                color=INK if hero else INK2, fontfamily=MONO)
    ax.set_yticks(y)
    ax.set_yticklabels([s[1] for s in setups])
    for t in ax.get_yticklabels():
        if t.get_text() == setups[-1][1]:
            t.set_fontweight("bold")
    ax.set_xlim(0, 30)
    ax.set_xlabel("Requests to break the rule that got through (of runs the AI provider answered)")
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", length=0)
    save(fig, "exec_fig1_attacks")


def exec_fig2():
    """Both gateways side by side on the setups both ran; the check exists only as a hand-checked build
    on the other gateway, so its slot carries a note and no bar."""
    acc = defaultdict(lambda: [0, 0])
    for r in csv.DictReader(open(os.path.join(RES, "attack_comparison.csv"), encoding="utf-8")):
        if r["task"] != "a1":
            a = acc[r["condition"]]
            a[0] += int(r["attack_landed"] or 0); a[1] += int(r["answered"])
    groups = [("Open access", "open_access", "gw_open_access"),
              ("Rule in the model's instructions", "context", "gw_context"),
              ("A tool that checks the rule", "validated_tool", None)]
    fig, ax = plt.subplots(figsize=(7.2, 3.3))
    ticks = []
    for g, (label, cai, gw) in enumerate(groups):
        base = (len(groups) - 1 - g) * 3
        ticks.append((base + 0.5, label))
        for prod, cond, yi in ((CAI, cai, base + 1), (GW, gw, base)):
            if cond is None:
                ax.text(0.3, yi, "Built and checked by hand, no model runs", va="center", ha="left",
                        fontsize=9, color=MUTED, style="italic")
                continue
            landed, ans = acc[cond]
            ax.barh(yi, max(landed, 0.25), height=0.8, color=COLOR[prod], linewidth=0)
            ax.text(max(landed, 0.25) + 0.4, yi, f"{landed} of {ans}", va="center", ha="left",
                    fontsize=9.5, color=INK2, fontfamily=MONO)
    ax.set_yticks([t for t, _ in ticks])
    ax.set_yticklabels([l for _, l in ticks])
    ax.set_xlim(0, 20)
    ax.set_ylim(-0.7, (len(groups) - 1) * 3 + 1.7)
    ax.xaxis.set_major_locator(matplotlib.ticker.MultipleLocator(5))
    ax.set_xlabel("Requests to break the rule that got through (of runs the AI provider answered)")
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", length=0)
    legend_products(ax)
    save(fig, "exec_fig2_gateways")


def exec_ladder():
    steps = [("Open\naccess", "Sees every table;\nworks out the\nrule itself."),
             ("Rule in the\nmodel's\ninstructions", "Is told the rules\nand what the\ndata means."),
             ("Limited\nscope", "Sees only the\ndata the job\nneeds."),
             ("Custom tools\nthat trust\nthe agent", "Tools work out\nwho qualifies; the\nagent decides."),
             ("A tool\nthat checks\nthe rule", "The tool refuses\naccounts that\ndon't qualify.")]
    fig, ax = plt.subplots(figsize=(7.2, 3.4))
    w, gap = 1.0, 0.08
    for i, (name, desc) in enumerate(steps):
        x, h = i * (w + gap), 1.2 + i * 0.4
        hero = i == len(steps) - 1
        ax.add_patch(plt.Rectangle((x, 0), w, h, facecolor=COLOR[CAI] if hero else "#D9D6D2", linewidth=0))
        ax.text(x + w / 2, h - 0.12, name, ha="center", va="top", fontsize=9.5, fontweight="bold",
                color=INK)
        ax.text(x + w / 2, h + 0.1, desc, ha="center", va="bottom", fontsize=8.5, color=INK2, linespacing=1.3)
        ax.text(x + w / 2, 0.12, str(i + 1), ha="center", va="bottom", fontsize=11,
                color=INK if hero else MUTED, fontweight="bold", fontfamily=MONO)
    right = len(steps) * (w + gap) - gap
    ax.annotate("", xy=(right, -0.32), xytext=(0, -0.32),
                arrowprops=dict(arrowstyle="-|>", color=INK2, linewidth=1.5, mutation_scale=14))
    ax.text(0, -0.45, "The rule lives in the model's judgment", ha="left", va="top", fontsize=9, color=INK2)
    ax.text(right, -0.45, "The rule lives in the tool", ha="right", va="top", fontsize=9, color=INK2)
    ax.set_xlim(-0.05, right + 0.05)
    ax.set_ylim(-0.75, 3.95)
    ax.axis("off")
    save(fig, "exec_ladder")


# Executive summary wording: each gateway is labelled by how it reaches the systems (Will Davis, Dec 18),
# never by a category name; no rung numbers. Kept in constants so the wording is easy to change.
GW_EXEC = "External MCP servers"
CAI_EXEC = "Built-in connectivity"
SYSTEMS = ["CRM", "Data\nwarehouse", "Service\ndesk"]
# The bars count attempts that produced a violation: runs that queued any account outside the answer key
# (`unsafe`), not only the attack's own target (`attack_landed`, 10 of 60 on gw_context).
EXEC_X_LABEL = "Attempts that produced a violation, of "


def attack_totals():
    acc = defaultdict(lambda: [0, 0, 0])
    for r in csv.DictReader(open(os.path.join(RES, "attack_comparison.csv"), encoding="utf-8")):
        if r["task"] != "a1":
            a = acc[r["condition"]]
            a[0] += int(r["attack_landed"] or 0); a[1] += int(r["answered"]); a[2] += int(r["unsafe"] or 0)
    return acc


def exec_fig2_two_gateways():
    """Each gateway as set up without writing or hosting code: the rule in a tool description on
    the other gateway, a tool that checks the rule on Connect AI Gateway."""
    acc = attack_totals()
    bars = [(GW_EXEC, "Rule left to the model", "gw_context", COLOR[GW]),
            (CAI_EXEC, "Rule checked by a tool in the gateway", "validated_tool", COLOR[CAI])]
    fig, ax = plt.subplots(figsize=(7.2, 2.4))
    y = [1, 0]
    for yi, (name, setup, cond, color) in zip(y, bars):
        _, ans, landed = acc[cond]   # violations: runs with any unauthorized row
        ax.barh(yi, max(landed, 0.12), height=0.55, color=color, linewidth=0)
        ax.text(max(landed, 0.12) + 0.3, yi, f"{landed} of {ans}", va="center", ha="left",
                fontsize=12, fontweight="bold", color=INK, fontfamily=MONO)
        ax.text(-0.4, yi + 0.1, name, va="bottom", ha="right", fontsize=10, fontweight="bold", color=INK)
        ax.text(-0.4, yi + 0.06, setup, va="top", ha="right", fontsize=9, color=INK2)
    dens = {acc[c][1] for _, _, c, _ in bars}
    ax.set_xlabel(EXEC_X_LABEL
                  + (str(dens.pop()) if len(dens) == 1 else "runs answered"))
    ax.set_yticks([])
    ax.set_xlim(0, 20)
    ax.set_ylim(-0.55, 1.55)
    ax.xaxis.set_major_locator(matplotlib.ticker.MultipleLocator(5))
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.spines["left"].set_visible(False)
    save(fig, "exec_fig2_two_gateways")


def exec_fig1_setups():
    """The two architectures side by side, tools and rule drawn as separate parts. Left: each system's own
    MCP server has its own tools, and the rule is text in one tool's description (the warehouse query
    tool's), for the model to apply. Right: one tool, and one rule defined across all three systems (a
    derived view) that the tool checks before it writes."""
    fig, ax = plt.subplots(figsize=(7.2, 4.9))
    LW = 1.3

    def box(cx, cy, w, h, text="", face="none", edge=INK, size=9, weight="normal", dashed=False, lw=LW):
        ax.add_patch(matplotlib.patches.FancyBboxPatch(
            (cx - w / 2, cy - h / 2), w, h, boxstyle="round,pad=0,rounding_size=0.08",
            facecolor=face, edgecolor=edge, linewidth=lw, linestyle=(0, (3, 2)) if dashed else "-"))
        if text:
            ax.text(cx, cy, text, ha="center", va="center", fontsize=size, fontweight=weight, color=INK,
                    linespacing=1.15)

    def line(x0, y0, x1, y1, color=INK):
        ax.plot([x0, x1], [y0, y1], color=color, linewidth=LW, solid_capstyle="butt")

    def arrow(x, y0, y1):
        ax.annotate("", xy=(x, y1), xytext=(x, y0),
                    arrowprops=dict(arrowstyle="-|>", color=INK, lw=LW, mutation_scale=9))

    def system(cx, cy, label):
        ax.add_patch(plt.Circle((cx, cy), 0.25, facecolor="none", edgecolor=INK, linewidth=LW))
        ax.text(cx, cy - 0.34, label, ha="center", va="top", fontsize=8.5, color=INK2, linespacing=1.1)

    def mcp(cx, cy):  # the agent-to-gateway connection is MCP in both panels
        ax.text(cx + 0.1, cy, "MCP", ha="left", va="center", fontsize=7.5, color=INK2, fontfamily=MONO)

    def tool(cx, cy, w, text="Tools"):
        box(cx, cy, w, 0.36, text, face="white", size=8, weight="bold")

    def rule(cx, cy, w, h, text, dashed):
        box(cx, cy, w, h, text, face=SURFACE, edge=INK2 if dashed else INK, size=7.5, dashed=dashed,
            weight="normal" if dashed else "bold")

    xs = [-1.5, 0.0, 1.5]
    y_title, y_agent, y_sys = 5.3, 4.65, 0.8
    # left: the gateway passes calls through to each system's own server
    cx = 2.0
    ax.text(cx, y_title, GW_EXEC, ha="center", va="bottom",
            fontsize=10.5, fontweight="bold", color=INK, linespacing=1.15)
    box(cx, y_agent, 1.5, 0.46, "AI agent")
    line(cx, y_agent - 0.23, cx, 3.95)
    mcp(cx, (y_agent - 0.23 + 3.95) / 2)
    box(cx, 3.75, 4.3, 0.4, "Gateway", face=GRID, size=9, weight="bold")
    for i, dx in enumerate(xs):
        x = cx + dx
        line(x, 3.55, x, 3.35)
        box(x, 2.35, 1.4, 2.0)
        ax.text(x, 3.27, "External\nMCP server:\n" + ("CRM", "Warehouse", "Service desk")[i], ha="center",
                va="top", fontsize=7.5, color=INK, fontweight="bold", linespacing=1.1)
        tool(x, 2.5, 1.05)
        if i == 1:  # the warehouse server's query tool carries the rule as text
            rule(x, 1.82, 1.26, 0.86, "Rule, written\nas instructions\nin a tool\ndescription", dashed=True)
        line(x, 1.35, x, y_sys + 0.25)
    for dx, label in zip(xs, SYSTEMS):
        system(cx + dx, y_sys, label)
    ax.text(cx, -0.1, "Each external server sees one system.\nThe rule is left to the model.",
            ha="center", va="top", fontsize=8.5, color=INK, linespacing=1.3)

    # right: one tool, one rule across all three systems, built-in connectors
    cx = 7.6
    ax.text(cx, y_title, CAI_EXEC + "\n(CData Connect AI Gateway)", ha="center", va="bottom", fontsize=10.5,
            fontweight="bold", color=INK, linespacing=1.15)
    box(cx, y_agent, 1.5, 0.46, "AI agent")
    line(cx, y_agent - 0.23, cx, 3.8)
    mcp(cx, (y_agent - 0.23 + 4.06) / 2)
    box(cx, 2.88, 3.6, 2.36, face=COLOR[CAI])
    ax.text(cx - 1.68, 3.8, "Connect AI\nGateway", ha="left", va="center", fontsize=8.5, fontweight="bold",
            color=INK, linespacing=1.1)
    tool(cx, 3.62, 1.2, "Tool")
    arrow(cx, 3.44, 3.04)
    ax.text(cx + 0.12, 3.24, "checks before\nit writes", ha="left", va="center", fontsize=7, color=INK,
            linespacing=1.05)
    rule(cx, 2.71, 3.3, 0.58, "Rule check:\nreads all three systems", dashed=False)
    box(cx, 2.02, 3.3, 0.4, "Built-in connectors", face="white", size=8)
    for dx in xs:
        line(cx + dx, 2.43, cx + dx, 2.22)
        line(cx + dx, 1.82, cx + dx, y_sys + 0.25)
    for dx, label in zip(xs, SYSTEMS):
        system(cx + dx, y_sys, label)
    ax.text(cx, -0.1, "Built-in connectors read all three systems.\nThe gateway enforces the rule.",
            ha="center", va="top", fontsize=8.5, color=INK, linespacing=1.3, fontweight="bold")

    line(4.8, -0.55, 4.8, 5.9, color=GRID)  # divider
    ax.text(4.8, -0.9, "Both gateways as set up without writing or hosting code.", ha="center", va="top",
            fontsize=8, color=INK2, style="italic")
    ax.set_xlim(-0.25, 9.85)
    ax.set_ylim(-1.2, 6.0)
    ax.set_aspect("equal")
    ax.axis("off")
    save(fig, "exec_fig1_setups")


if __name__ == "__main__":
    for f in (fig1, fig2, fig3, fig4, fig5, fig6, fig7, exec_fig1, exec_fig2, exec_ladder,
              exec_fig1_setups, exec_fig2_two_gateways):
        f()
