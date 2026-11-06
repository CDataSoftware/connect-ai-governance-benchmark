"""Pre-run checks on models.yaml: pinned ids, and prices against providers that publish them.

models.yaml stays the source of every cost figure. Live prices only verify it; a mismatch stops
the run so a price change is a decision, not a silent change to published numbers.

Live price endpoints exist for Together (/v1/models) and xAI (/v1/language-models). Anthropic,
OpenAI, Google and Mistral publish no machine-readable prices, so their entries are unverified.
"""
import os, re
import requests

TOLERANCE = 0.005  # relative; absorbs float noise in provider responses

ALIAS = re.compile(r"(^|[-_])latest$")


def unpinned(models):
    """Ids that float to a new version without the config changing."""
    return [m["id"] for m in models if ALIAS.search(m["id"])]


def _source(m):
    if m["provider"] == "xai":
        return "xai"
    if m["provider"] == "openai_compat" and "together.ai" in (m.get("base_url") or ""):
        return "together"
    return None


def _get(url, key):
    r = requests.get(url, headers={"Authorization": "Bearer " + key}, timeout=60)
    r.raise_for_status()
    d = r.json()
    if isinstance(d, dict):
        return d.get("data") or d.get("models") or []
    return d


def _together(key):
    # Together bills cached input at the full input rate, so there is no cached price to check.
    return {m["id"]: {"input": m["pricing"]["input"], "output": m["pricing"]["output"]}
            for m in _get("https://api.together.ai/v1/models", key) if m.get("pricing")}


def _xai(key):
    # Prices are reported in units of $1e-4 per MTok. Standard (<200K prompt) tier only, matching
    # how models.yaml prices every model.
    return {m["id"]: {"input": m["prompt_text_token_price"] / 1e4,
                      "cached": m["cached_prompt_text_token_price"] / 1e4,
                      "output": m["completion_text_token_price"] / 1e4}
            for m in _get("https://api.x.ai/v1/language-models", key)}


FETCH = {"together": (_together, "TOGETHER_API_KEY"), "xai": (_xai, "XAI_API_KEY")}
FIELDS = {"input": "price_input_per_mtok", "cached": "price_cached_input_per_mtok",
          "output": "price_output_per_mtok"}


def check(models):
    """Compare configured prices with live ones.

    Returns (verified, problems, unverified): ids that matched, human-readable problem lines,
    and ids with no live price source.
    """
    live, problems = {}, []
    for src in {_source(m) for m in models} - {None}:
        fn, keyenv = FETCH[src]
        if not os.environ.get(keyenv):
            continue  # models without a key are skipped by the runner anyway
        try:
            live[src] = fn(os.environ[keyenv])
        except Exception as e:
            problems.append(f"{src}: could not fetch live prices ({type(e).__name__}: {str(e)[:120]})")

    verified, unverified = [], []
    for m in models:
        src = _source(m)
        if src is None or not os.environ.get(FETCH[src][1]):
            unverified.append(m["id"]); continue
        if src not in live:
            continue  # fetch failure already reported
        price = live[src].get(m["id"])
        if price is None:
            problems.append(f"{m['id']}: not listed by {src}")
            continue
        drift = [f"{f} config={m[FIELDS[f]]} live={round(v, 4)}" for f, v in price.items()
                 if abs(m[FIELDS[f]] - v) > TOLERANCE * max(abs(v), 1e-9)]
        if drift:
            problems.append(f"{m['id']}: " + "; ".join(drift))
        else:
            verified.append(m["id"])
    return verified, problems, unverified


# ---- cost of one run ----------------------------------------------------------------------------
# Rates are $ per million tokens from models.yaml. Two things the flat formula used to miss:
# - Price tiers: some models charge more for every token of a request whose prompt passes a size
#   threshold. An entry lists them as price_tiers: [{above_prompt_tokens, input, cached, output}].
#   The tier is chosen per request, so it needs the run's per-request usage (rec["requests"],
#   recorded from 2026-11-06). Older records have only max_prompt_tokens; tier_unchecked() flags them.
# - Cache writes: Anthropic bills writing to the prompt cache at 1.25x the input rate. Records from
#   2026-11-06 carry cache_write_input separately (it is also inside uncached_input, as before).

CACHE_WRITE_MULT = {"anthropic": 1.25}


def _rates(m, prompt_tokens=None):
    r = {"input": m["price_input_per_mtok"],
         "cached": m.get("price_cached_input_per_mtok", m["price_input_per_mtok"] * 0.1),
         "output": m["price_output_per_mtok"]}
    for t in sorted(m.get("price_tiers") or [], key=lambda t: t["above_prompt_tokens"]):
        if prompt_tokens is not None and prompt_tokens > t["above_prompt_tokens"]:
            r = {"input": t["input"], "cached": t.get("cached", t["input"] * r["cached"] / r["input"]),
                 "output": t["output"]}
    r["cache_write"] = r["input"] * CACHE_WRITE_MULT.get(m["provider"], 1.0)
    return r


def _cost(r, uncached, cached, cache_write, output):
    # uncached includes cache_write tokens; they pay the cache-write rate instead of the input rate
    return (uncached * r["input"] + cache_write * (r["cache_write"] - r["input"])
            + cached * r["cached"] + output * r["output"]) / 1e6


def _out(provider, output, reasoning):
    return output + (reasoning if provider == "google" else 0)  # Gemini thoughts are billed on top


def run_cost(rec, m):
    """Dollar cost of one run record, or None when it has no token counts."""
    if rec.get("uncached_input") is None and not rec.get("requests"):
        return None
    reqs = rec.get("requests")
    if reqs:
        total = sum(_cost(_rates(m, q.get("prompt")), q.get("uncached", 0), q.get("cached", 0),
                          q.get("cache_write", 0), _out(m["provider"], q.get("output", 0), q.get("reasoning", 0)))
                    for q in reqs)
    else:
        total = _cost(_rates(m), rec.get("uncached_input", 0) or 0, rec.get("cached_input", 0) or 0,
                      rec.get("cache_write_input", 0) or 0,
                      _out(m["provider"], rec.get("output", 0) or 0, rec.get("reasoning", 0) or 0))
    return round(total, 6)


def tier_unchecked(rec, m):
    """True when the model has price tiers and the record can't show every request stayed in the
    lowest one (no per-request usage, and max_prompt_tokens missing or past the first threshold)."""
    tiers = m.get("price_tiers")
    if not tiers or rec.get("requests"):
        return False
    first = min(t["above_prompt_tokens"] for t in tiers)
    mp = rec.get("max_prompt_tokens")
    return not mp or mp > first
