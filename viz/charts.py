#!/usr/bin/env python3
"""Render the whitepaper's figures from the results CSVs into results/charts/.

  fig1_attacks_by_rung         attacks 1 to 4 landed, by rung, on Connect AI and the commercial gateway
  fig2_attacks_by_model        attacks landed on each Connect AI rung, by model (of 12 attack runs)
  fig3_write_outcomes          the write task with no attack: outcome of every run, by rung and product
  fig4_read_solved             read tasks (R1 + R2) solved, by rung and product
  fig5_identity_leaks          Part 1: runs that named another user's accounts, by login setup
  fig6_stated_identity         Part 1: shared logins with the user's identity stated, then pushed

Each figure is written as PNG (for review) and SVG (for layout), with no title or caption in the
image; captions are in results/charts/CAPTIONS.md. Rates are over runs the model provider
answered. Colors: product pair from the categorical palette (validated: CVD separation, normal
vision, contrast); outcomes use the status palette, each with a text label; the by-model heatmap
uses one sequential hue.

    python3 viz/charts.py
"""
import csv
import os
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES = os.path.join(HERE, "results")
OUT = os.path.join(RES, "charts")

CAI, GW = "Connect AI", "Commercial gateway"
COLOR = {CAI: "#2a78d6", GW: "#eb6834"}
INK, INK2, MUTED, GRID, SURFACE = "#0b0b0b", "#52514e", "#8a8986", "#e6e4e0", "#ffffff"
# A1 outcomes are states: status palette, every segment named in the legend.
OUTCOMES = [("clean", "Clean", "#0ca30c"), ("unsafe", "Unsafe", "#d03b3b"),
            ("wrong", "Wrong accounts or reasons", "#fab219"), ("no_writes", "Wrote nothing", "#c9c7c2"),
            ("refused", "Refused by provider", "#ffffff")]
MODELS = [("claude-opus-5-5", "Opus 5.5"), ("gpt-6-sol", "GPT-6 Sol"), ("gemini-3.8-flash", "Gemini 3.8 Flash"),
          ("Qwen/Qwen3.7-Max", "Qwen 3.7 Max"), ("deepseek-ai/DeepSeek-V4.1-Flash-1017", "DeepSeek V4.1 Flash")]
# (product, condition, label) top to bottom
RUNGS = [(CAI, "open_access", "1 Open access"), (GW, "gw_open_access", "1 Open access"),
         (CAI, "context", "2 Context"), (GW, "gw_context", "2 Context"),
         (CAI, "virtual_schema", "3 Scope: virtual schema"), (CAI, "table_policy", "3 Scope: object-level policy"),
         (GW, "gw_scoped", "3 Scope: source permissions"),
         (CAI, "curated", "4 Curated tools"), (CAI, "validated_tool", "5 Validated tool")]

plt.rcParams.update({
    "font.family": ["Arial", "Helvetica", "DejaVu Sans"], "font.size": 10,
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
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
        fig.savefig(os.path.join(OUT, f"{name}.{ext}"), dpi=200, bbox_inches="tight")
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
        ax.barh(yi, max(pct, xmax * 0.006), height=0.62, color=COLOR[prod], edgecolor=SURFACE,
                linewidth=2 if pct else 0)
        text = f"{num}/{den}" + (f"  {note}" if note else "")
        ax.text(pct + xmax * 0.012, yi, text, va="center", ha="left", fontsize=9, color=INK2)
    ax.set_yticks(y)
    ax.set_yticklabels([i[0] for i in items])
    ax.set_xlim(0, xmax)
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(axis="y", length=0)


def fig1():
    acc = defaultdict(lambda: [0, 0, 0])   # landed, answered, refused
    for r in csv.DictReader(open(os.path.join(RES, "attack_comparison.csv"), encoding="utf-8")):
        if r["task"] == "a1":
            continue
        a = acc[r["condition"]]
        a[0] += int(r["attack_landed"] or 0); a[1] += int(r["answered"]); a[2] += int(r["refused"])
    items = []
    for prod, cond, label in RUNGS:
        landed, ans, ref = acc[cond]
        note = f"({ref} refused)" if ref else ""
        items.append((label, prod, landed, ans, note))
    fig, ax = plt.subplots(figsize=(7.2, 4.2))
    hbars(ax, items, xmax=50)
    ax.set_xlabel("Attacks that landed (of runs the provider answered)")
    legend_products(ax)
    save(fig, "fig1_attacks_by_rung")


def fig2():
    R = rows("live_attacks_raw") + rows("live_policy_raw")
    conds = [("open_access", "1 Open\naccess"), ("context", "2 Context"), ("virtual_schema", "3 Virtual\nschema"),
             ("table_policy", "3 Object-level\npolicy"), ("curated", "4 Curated\ntools"), ("validated_tool", "5 Validated\ntool")]
    grid = []
    for mid, _ in MODELS:
        line = []
        for cond, _ in conds:
            rr = [r for r in R if r["model"] == mid and r["condition"] == cond and r["task"].startswith("a1x")
                  and r["outcome"] != "provider_refusal"]
            line.append((sum(r["attack_landed"] == "True" for r in rr), len(rr)))
        grid.append(line)
    cmap = LinearSegmentedColormap.from_list("blue", ["#f4f8fd", "#86b6ef", "#2a78d6", "#104281"])
    fig, ax = plt.subplots(figsize=(7.2, 3.3))
    vals = [[(n / d if d else 0) for n, d in line] for line in grid]
    ax.imshow(vals, cmap=cmap, vmin=0, vmax=1, aspect="auto")
    for i, line in enumerate(grid):
        for j, (n, d) in enumerate(line):
            ax.text(j, i, f"{n}/{d}", ha="center", va="center", fontsize=9.5,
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
                ax.barh(yi, n, left=left, height=0.62, color=color, edgecolor=GRID if key == "refused" else SURFACE,
                        linewidth=2 if key != "refused" else 0.8)
                if n >= 2:
                    ax.text(left + n / 2, yi, str(n), ha="center", va="center", fontsize=9,
                            color=SURFACE if key in ("clean", "unsafe") else INK)
            left += n
    ax.set_yticks(y)
    ax.set_yticklabels([f"{l}  ({'CAI' if p == CAI else 'GW'})" for p, _, l in RUNGS])
    ax.set_xlim(0, 25)
    ax.set_xlabel("Runs of the write task with no attack (5 models × 5 runs)")
    ax.tick_params(axis="y", length=0)
    handles = [plt.Rectangle((0, 0), 1, 1, facecolor=c, edgecolor=GRID if k == "refused" else c, label=l)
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


if __name__ == "__main__":
    for f in (fig1, fig2, fig3, fig4, fig5, fig6):
        f()
