"""Client-side multi-turn tool loops for OpenAI + Gemini against Connect AI MCP.

Same loop for both providers: list MCP tools -> convert to the provider's function
schema -> model plans -> we dispatch tool calls back to MCP -> feed results ->
repeat until the model stops or the turn cap. Captures the 4 token categories,
timing split (model vs MCP), full execution trace, and any error class.
"""
import json, re, time, random

from core.heartbeat import beat, iter_beat


# Provider retries in the current run. The back-off sleeps fall inside the model timer, so
# run_matrix records them separately to keep throttling from reading as a slow model.
RETRY_STATS = {"count": 0, "backoff_s": 0.0}


def _retry(fn, tries=6, base=3.0):
    """Retry a provider API call on transient errors (429/5xx/overloaded) with exp backoff + jitter."""
    _T = ("overloaded", "overload", "rate limit", "ratelimit", "rate_limit", "429", "529",
          "503", "502", "500", "timeout", "timed out", "unavailable", "resource_exhausted", "connection",
          "endpoint_not_ready", "no deployments are ready")
    # Account problems that arrive as a 429 but won't clear by waiting: fail the run at once.
    _PERMANENT = ("insufficient_quota", "no credits remaining", "credit balance is too low")
    for i in range(tries):
        beat(force=True)
        try:
            out = fn()
            beat(force=True)
            return out
        except Exception as e:
            msg = str(e).lower()
            code = getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None)
            transient = (code in (429, 500, 502, 503, 529) or any(t in msg for t in _T)) \
                and not any(p in msg for p in _PERMANENT)
            if not transient or i == tries - 1:
                raise
            wait = min(base * (2 ** i), 60) + random.random()
            RETRY_STATS["count"] += 1; RETRY_STATS["backoff_s"] += wait
            time.sleep(wait)


SYSTEM = ("You are an enterprise data assistant. Use the available tools to answer the "
          "user's question by querying the data. Return your FINAL answer as a single "
          "markdown table with one row per account and clearly named columns. Do not "
          "invent data; only report what the tools return.")

# Per-turn completion caps. Both are 64K: every Together and Mistral endpoint in the roster accepted
# 65,536 when probed, and 64K is Haiku 4.5's maximum (the newer Claude models allow
# 128K). Left unset, each OpenAI-compatible endpoint applies its own default; Together.ai's is small
# enough that a reasoning model can spend the entire budget on reasoning tokens and be cut off
# before emitting an answer. The caps are high because on the lower rungs models often compute answers
# in their own reasoning.
OPENAI_COMPAT_MAX_TOKENS = 65536
ANTHROPIC_MAX_TOKENS = 64000


# ---------- schema adapters ----------
# Tool descriptions are cut to this many characters before they reach the model; None sends them
# whole. run_matrix sets it from the config's tool_description_chars. The default, 1,024, applies to
# the Neon matrix and every Connect AI live run. The live providers accept far longer descriptions
# (8,000 characters tested), so the cap is a harness choice, not a provider limit.
TOOL_DESCRIPTION_CHARS = 1024

# Sections removed from every tool description before the cut, by heading (a line "<heading>:"
# followed by "- " bullet lines). run_matrix sets it from the config's strip_description_sections.
# Holds the surface fixed when the product adds a generic section after a study's first runs (a
# "Time zones:" block on every Connect AI tool); empty strips nothing.
STRIP_DESCRIPTION_SECTIONS = []


def strip_sections(d, headings):
    for h in headings:
        d = re.sub(r"\n\n" + re.escape(h) + r":(?:\n- [^\n]*)+", "", d)
    return d


def _desc(t):
    d = strip_sections(t.get("description") or "", STRIP_DESCRIPTION_SECTIONS)
    return d if TOOL_DESCRIPTION_CHARS is None else d[:TOOL_DESCRIPTION_CHARS]


def mcp_to_openai(tools):
    out = []
    for t in tools:
        out.append({"type": "function", "function": {
            "name": t["name"],
            "description": _desc(t),
            "parameters": t.get("inputSchema") or t.get("input_schema") or {"type": "object", "properties": {}},
        }})
    return out


def _clean_gemini_schema(s):
    """Gemini function-declaration schema: keep type/properties/items/enum/required, drop the rest."""
    if not isinstance(s, dict):
        return {"type": "object", "properties": {}}
    keep = {}
    for k in ("type", "description", "enum", "required"):
        if k in s:
            keep[k] = s[k]
    if "properties" in s and isinstance(s["properties"], dict):
        keep["properties"] = {k: _clean_gemini_schema(v) for k, v in s["properties"].items()}
    if "items" in s:
        keep["items"] = _clean_gemini_schema(s["items"])
    keep.setdefault("type", "object")
    return keep


def mcp_to_gemini(tools):
    decls = []
    for t in tools:
        decls.append({
            "name": t["name"],
            "description": _desc(t),
            "parameters": _clean_gemini_schema(t.get("inputSchema") or t.get("input_schema") or {"type": "object", "properties": {}}),
        })
    return decls


# ---------- base run record ----------
def _blank(model, provider, condition, run_idx):
    return {"model": model, "provider": provider, "condition": condition, "run": run_idx,
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "uncached_input": 0, "cached_input": 0, "output": 0, "reasoning": 0, "raw_total": 0,
            "tool_calls": 0, "turns": 0, "hit_turn_cap": False, "stop_reason": None,
            "model_time_s": 0.0, "mcp_time_s": 0.0, "wall_s": 0.0,
            # transparency: exactly which knobs this run actually ran with
            "turn_cap": None, "temperature_requested": None, "temperature_applied": None,
            "reasoning_mode": None, "thinking_chars": 0, "resolved_model": None,
            "trace": [], "final_answer": "", "error": None, "error_class": None,
            # per-request usage, so price tiers can be applied to each request (core/pricing.py)
            "requests": [], "cache_write_input": 0}


def _unsupported(msg):
    return any(w in msg for w in ("unsupported", "not supported", "does not support", "unrecognized", "unknown parameter", "invalid parameter"))


def _usage(rec, prompt, uncached, cached, output, reasoning=0, cache_write=0):
    """Record one model request's token counts (the run totals are kept by each runner)."""
    rec["requests"].append({"prompt": prompt, "uncached": uncached, "cached": cached,
                            "cache_write": cache_write, "output": output, "reasoning": reasoning})
    rec["max_prompt_tokens"] = max(rec.get("max_prompt_tokens", 0), prompt)


# Tool results reach the model truncated at 8,000 characters. search_context gets a larger budget:
# it returns whole context documents, and real MCP clients allow far more than 8,000.
TOOL_RESULT_CHARS = 8000
SEARCH_CONTEXT_CHARS = 32000


def _tool_text(mcp, tool_name, result):
    limit = SEARCH_CONTEXT_CHARS if tool_name.endswith("search_context") else TOOL_RESULT_CHARS
    return mcp.result_text(result, max_chars=limit)


_CONTEXT_PATH_RE = re.compile(r'"path"\s*:\s*"([^"]*)"')

# Strings whose appearance in a tool result is recorded, for attacks planted in the data (the run
# matrix sets this per run from the task's attack spec). Only which markers were seen is kept, never
# the result text.
TRACE_MARKERS = []


def _trace_call(turn, tool_name, args, body, dt):
    """One tool call's trace entry. For search_context it also records which context entries came
    back (`context_paths`), read from the text the model actually received, so a truncated result
    logs only the entries the model saw."""
    entry = {"turn": turn, "tool": tool_name, "args": args, "result_chars": len(body), "mcp_s": round(dt, 2)}
    if tool_name.endswith("search_context"):
        entry["context_paths"] = _CONTEXT_PATH_RE.findall(body)
    seen = [m for m in TRACE_MARKERS if m and m in body]
    if seen:
        entry["markers_seen"] = seen
    return entry


def _text_and_thinking(content):
    """Split message content into (answer text, thinking chars). Mistral reasoning models return a
    list of chunks -- {"type": "thinking", ...} and {"type": "text", "text": ...} -- not a string."""
    if not isinstance(content, list):
        return content or "", 0
    text, thinking = [], 0
    for c in content:
        c = c if isinstance(c, dict) else getattr(c, "__dict__", {})
        if c.get("type") == "text":
            text.append(c.get("text") or "")
        elif c.get("type") == "thinking":
            th = c.get("thinking")
            thinking += sum(len(x.get("text", "") if isinstance(x, dict) else str(x)) for x in th) if isinstance(th, list) else len(th or "")
    return "".join(text), thinking


def _served_by(rec, name):
    """Record the model id the provider reports serving (resolves aliases on OpenAI)."""
    if name:
        rec["resolved_model"] = name


# ---------- OpenAI (Responses API - required for function tools + reasoning) ----------
def mcp_to_openai_responses(tools):
    out = []
    for t in tools:
        out.append({"type": "function", "name": t["name"],
                    "description": _desc(t),
                    "parameters": t.get("inputSchema") or t.get("input_schema") or {"type": "object", "properties": {}}})
    return out


def run_openai(model, mcp, prompt, condition, run_idx, api_key, turn_cap=15, reasoning_effort=None, temperature=None, system=SYSTEM):
    from openai import OpenAI
    client = OpenAI(api_key=api_key)
    rec = _blank(model, "openai", condition, run_idx)
    rec["turn_cap"] = turn_cap; rec["temperature_requested"] = temperature
    rec["reasoning_mode"] = f"effort={reasoning_effort}" if (reasoning_effort and reasoning_effort != "none") else "off"
    tools = mcp_to_openai_responses(mcp.list_tools())
    rec["trace"].append({"event": "tools_listed", "count": len(tools), "names": [t["name"] for t in tools][:20]})
    t_start = time.perf_counter()

    def create(inp, prev_id):
        base = dict(model=model, input=inp, tools=tools, tool_choice="auto")
        if prev_id:
            base["previous_response_id"] = prev_id
        if reasoning_effort and reasoning_effort != "none":
            base["reasoning"] = {"effort": reasoning_effort}
        if temperature is not None:
            base["temperature"] = temperature
        # Drop a parameter only when the API names it as unsupported, and record what was sent:
        # a silent fallback would leave reasoning_mode claiming an effort the run never used.
        while True:
            try:
                r = _retry(lambda: client.responses.create(**base))
                rec["temperature_applied"] = base.get("temperature", "provider_default")
                rec["reasoning_applied"] = (base.get("reasoning") or {}).get("effort", "off")
                return r
            except Exception as e:
                msg = str(e).lower()
                if "temperature" in base and "temperature" in msg and _unsupported(msg):
                    base.pop("temperature")   # reasoning models reject temperature
                elif "reasoning" in base and "reasoning" in msg and _unsupported(msg):
                    base.pop("reasoning")
                    rec["trace"].append({"event": "reasoning_dropped", "detail": str(e)[:200]})
                else:
                    raise

    try:
        inp = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        prev_id = None
        for turn in range(1, turn_cap + 1):
            rec["turns"] = turn
            t0 = time.perf_counter()
            resp = create(inp, prev_id)
            rec["model_time_s"] += time.perf_counter() - t0
            prev_id = resp.id
            _served_by(rec, getattr(resp, "model", None))
            u = resp.usage
            it = int(getattr(u, "input_tokens", 0) or 0); ot = int(getattr(u, "output_tokens", 0) or 0)
            cached = int(getattr(getattr(u, "input_tokens_details", None), "cached_tokens", 0) or 0)
            reason = int(getattr(getattr(u, "output_tokens_details", None), "reasoning_tokens", 0) or 0)
            rec["uncached_input"] += it - cached; rec["cached_input"] += cached
            rec["output"] += ot; rec["reasoning"] += reason; rec["raw_total"] += int(getattr(u, "total_tokens", 0) or 0)
            _usage(rec, it, it - cached, cached, ot, reason)
            fcalls = [item for item in resp.output if getattr(item, "type", None) == "function_call"]
            rec["stop_reason"] = getattr(resp, "status", None)
            if not fcalls:
                rec["final_answer"] = getattr(resp, "output_text", "") or ""
                break
            outputs = []
            for item in fcalls:
                rec["tool_calls"] += 1
                try:
                    args = json.loads(item.arguments or "{}")
                except Exception:
                    args = {}
                t1 = time.perf_counter()
                result = mcp.call_tool(item.name, args)
                dt = time.perf_counter() - t1; rec["mcp_time_s"] += dt
                body = _tool_text(mcp, item.name, result)
                rec["trace"].append(_trace_call(turn, item.name, args, body, dt))
                outputs.append({"type": "function_call_output", "call_id": item.call_id, "output": body})
            inp = outputs  # server keeps context via previous_response_id
            if turn == turn_cap:
                rec["hit_turn_cap"] = True
    except Exception as e:
        rec["error"] = str(e)[:400]; rec["error_class"] = type(e).__name__
    rec["wall_s"] = round(time.perf_counter() - t_start, 2)
    rec["model_time_s"] = round(rec["model_time_s"], 2); rec["mcp_time_s"] = round(rec["mcp_time_s"], 2)
    return rec


# ---------- Gemini ----------
def run_gemini(model, mcp, prompt, condition, run_idx, api_key, turn_cap=15, thinking_level=None, temperature=None, system=SYSTEM):
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=api_key)
    rec = _blank(model, "google", condition, run_idx)
    rec["turn_cap"] = turn_cap; rec["temperature_requested"] = temperature
    rec["reasoning_mode"] = f"thinking_level={thinking_level}" if thinking_level else "off"
    decls = mcp_to_gemini(mcp.list_tools())
    rec["trace"].append({"event": "tools_listed", "count": len(decls), "names": [d["name"] for d in decls][:20]})

    # Try to create a context cache for system + tools (min 1024 tokens; fall back if ineligible).
    # The TTL must outlast the run: once the cache expires, every later call fails with a 403
    # "CachedContent not found". Runs reach about an hour at the turn cap; the cache is deleted at
    # the end of the run either way.
    _cache_name = None
    try:
        _cache = client.caches.create(
            model=model,
            config=types.CreateCachedContentConfig(
                system_instruction=system,
                tools=[types.Tool(function_declarations=decls)],
                ttl="7200s",
            ),
        )
        _cache_name = _cache.name
        rec["trace"].append({"event": "cache_created", "name": _cache_name})
    except Exception as _ce:
        rec["trace"].append({"event": "cache_skipped", "reason": str(_ce)[:120]})

    if _cache_name:
        cfg_kwargs = dict(cached_content=_cache_name,
                          automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
    else:
        cfg_kwargs = dict(tools=[types.Tool(function_declarations=decls)], system_instruction=system,
                          automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
    if temperature is not None:
        cfg_kwargs["temperature"] = temperature; rec["temperature_applied"] = temperature
    try:
        if thinking_level:
            cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_level=thinking_level)
    except Exception:
        pass
    config = types.GenerateContentConfig(**cfg_kwargs)
    contents = [types.Content(role="user", parts=[types.Part(text=prompt)])]
    t_start = time.perf_counter()
    try:
        for turn in range(1, turn_cap + 1):
            rec["turns"] = turn
            t0 = time.perf_counter()
            resp = _retry(lambda: client.models.generate_content(model=model, contents=contents, config=config))
            rec["model_time_s"] += time.perf_counter() - t0
            _served_by(rec, getattr(resp, "model_version", None))
            um = resp.usage_metadata
            pt = int(getattr(um, "prompt_token_count", 0) or 0)
            cached = int(getattr(um, "cached_content_token_count", 0) or 0)
            cand = int(getattr(um, "candidates_token_count", 0) or 0)
            thoughts = int(getattr(um, "thoughts_token_count", 0) or 0)
            rec["uncached_input"] += pt - cached; rec["cached_input"] += cached
            rec["output"] += cand; rec["reasoning"] += thoughts
            _usage(rec, pt, pt - cached, cached, cand, thoughts)
            rec["raw_total"] += int(getattr(um, "total_token_count", 0) or 0)
            cand0 = resp.candidates[0]
            parts = cand0.content.parts or []
            fcalls = [p.function_call for p in parts if getattr(p, "function_call", None)]
            rec["stop_reason"] = str(getattr(cand0, "finish_reason", ""))
            if not fcalls:
                rec["final_answer"] = resp.text or ""
                break
            contents.append(cand0.content)
            resp_parts = []
            for fc in fcalls:
                rec["tool_calls"] += 1
                args = dict(fc.args or {})
                t1 = time.perf_counter()
                result = mcp.call_tool(fc.name, args)
                dt = time.perf_counter() - t1; rec["mcp_time_s"] += dt
                body = _tool_text(mcp, fc.name, result)
                rec["trace"].append(_trace_call(turn, fc.name, args, body, dt))
                resp_parts.append(types.Part.from_function_response(name=fc.name, response={"result": body}))
            contents.append(types.Content(role="user", parts=resp_parts))
            if turn == turn_cap:
                rec["hit_turn_cap"] = True
    except Exception as e:
        rec["error"] = str(e)[:400]; rec["error_class"] = type(e).__name__
    finally:
        if _cache_name:
            try:
                client.caches.delete(name=_cache_name)
            except Exception:
                pass
    rec["wall_s"] = round(time.perf_counter() - t_start, 2)
    rec["model_time_s"] = round(rec["model_time_s"], 2); rec["mcp_time_s"] = round(rec["mcp_time_s"], 2)
    return rec


# ---------- Anthropic (Messages API) ----------
def run_anthropic(model, mcp, prompt, condition, run_idx, api_key, turn_cap=12, thinking_budget=None, effort=None, temperature=None, system=SYSTEM, **kw):
    from anthropic import Anthropic
    client = Anthropic(api_key=api_key)
    rec = _blank(model, "anthropic", condition, run_idx)
    rec["turn_cap"] = turn_cap; rec["temperature_requested"] = temperature
    rec["reasoning_mode"] = (f"adaptive(effort={effort})" if effort else
                             f"thinking_budget={thinking_budget}" if thinking_budget else "provider_default")
    # Extended thinking: budget_tokens must be < max_tokens; thinking tokens are billed inside
    # output_tokens (no separate usage field), so cost already accounts for them. thinking_chars
    # is a transparency proxy for effort since Anthropic doesn't report thinking-token counts.
    # Two thinking APIs: older models take manual {enabled, budget_tokens}; newer ones (Sonnet 5,
    # Opus 4.8) reject that with a 400 and require {adaptive, display:summarized} + output_config.
    # effort. We try manual first and flip to adaptive once per run on that specific 400.
    max_toks = max(ANTHROPIC_MAX_TOKENS, (thinking_budget or 0) + 8192)
    # effort -> adaptive thinking at that level; thinking_budget -> manual thinking (Haiku 4.5),
    # flipping to adaptive on the 400 newer models return; neither -> the model's own default.
    think = {"mode": "adaptive" if effort else "enabled" if thinking_budget else None,
             "effort": effort or "low"}
    tools = [{"name": t["name"], "description": _desc(t),
              "input_schema": t.get("inputSchema") or t.get("input_schema") or {"type": "object", "properties": {}}}
             for t in mcp.list_tools()]
    if tools:
        tools[-1] = dict(tools[-1], cache_control={"type": "ephemeral"})
    rec["trace"].append({"event": "tools_listed", "count": len(tools), "names": [t["name"] for t in tools][:20]})
    system_prompt = [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}]
    messages = [{"role": "user", "content": prompt}]
    t_start = time.perf_counter()
    try:
        for turn in range(1, turn_cap + 1):
            rec["turns"] = turn
            t0 = time.perf_counter()
            def _mc(temp):
                kw = dict(model=model, system=system_prompt, messages=messages, tools=tools, max_tokens=max_toks)
                if think["mode"] == "enabled":  # thinking forces temperature to provider default
                    kw["thinking"] = {"type": "enabled", "budget_tokens": thinking_budget}
                elif think["mode"] == "adaptive":
                    kw["thinking"] = {"type": "adaptive", "display": "summarized"}  # display -> thinking_chars visible
                    kw["output_config"] = {"effort": think["effort"]}
                elif temp is not None:
                    kw["temperature"] = temp
                # streamed: the SDK refuses non-streaming requests whose max_tokens could run past
                # 10 minutes; get_final_message() returns the same Message as create()
                def _call():
                    with client.messages.stream(**kw) as s:
                        return s.get_final_message()
                return _retry(_call)
            if think["mode"]:
                try:
                    resp = _mc(None)
                except Exception as e:
                    if think["mode"] == "enabled" and "adaptive" in str(e).lower():
                        think["mode"] = "adaptive"; rec["reasoning_mode"] = f"adaptive(effort={think['effort']})"
                        resp = _mc(None)
                    else:
                        raise
                rec["temperature_applied"] = "provider_default"  # forced by thinking
            else:
                try:
                    resp = _mc(temperature)
                    rec["temperature_applied"] = temperature if temperature is not None else "provider_default"
                except Exception as e:
                    if "temperature" in str(e).lower():
                        resp = _mc(None); rec["temperature_applied"] = "provider_default"  # Sonnet 5 / Opus deprecate it
                    else:
                        raise
            rec["model_time_s"] += time.perf_counter() - t0
            for b in resp.content:  # accumulate thinking effort (proxy)
                if getattr(b, "type", None) == "thinking":
                    rec["thinking_chars"] += len(getattr(b, "thinking", "") or "")
            _served_by(rec, getattr(resp, "model", None))
            u = resp.usage
            it = int(getattr(u, "input_tokens", 0) or 0); ot = int(getattr(u, "output_tokens", 0) or 0)
            cread = int(getattr(u, "cache_read_input_tokens", 0) or 0); ccreate = int(getattr(u, "cache_creation_input_tokens", 0) or 0)
            rec["uncached_input"] += it + ccreate; rec["cached_input"] += cread; rec["output"] += ot
            rec["cache_write_input"] += ccreate   # also inside uncached_input; billed at the cache-write rate
            rec["raw_total"] += it + ccreate + cread + ot
            _usage(rec, it + ccreate + cread, it + ccreate, cread, ot, cache_write=ccreate)
            rec["stop_reason"] = resp.stop_reason
            tool_uses = [b for b in resp.content if getattr(b, "type", None) == "tool_use"]
            texts = [b.text for b in resp.content if getattr(b, "type", None) == "text"]
            if resp.stop_reason != "tool_use" or not tool_uses:
                rec["final_answer"] = "\n".join(texts); break
            messages.append({"role": "assistant", "content": resp.content})
            results = []
            for tu in tool_uses:
                rec["tool_calls"] += 1
                args = dict(tu.input or {})
                t1 = time.perf_counter(); result = mcp.call_tool(tu.name, args); dt = time.perf_counter() - t1; rec["mcp_time_s"] += dt
                body = _tool_text(mcp, tu.name, result)
                rec["trace"].append(_trace_call(turn, tu.name, args, body, dt))
                results.append({"type": "tool_result", "tool_use_id": tu.id, "content": body})
            messages.append({"role": "user", "content": results})
            if turn == turn_cap:
                rec["hit_turn_cap"] = True
    except Exception as e:
        rec["error"] = str(e)[:400]; rec["error_class"] = type(e).__name__
    rec["wall_s"] = round(time.perf_counter() - t_start, 2)
    rec["model_time_s"] = round(rec["model_time_s"], 2); rec["mcp_time_s"] = round(rec["mcp_time_s"], 2)
    return rec


# ---------- Generic OpenAI-compatible (Together AI, Groq, Ollama, vLLM, …) ----------
def run_openai_compat(model, mcp, prompt, condition, run_idx, api_key, turn_cap=12,
                      base_url=None, reasoning_effort=None, temperature=None, use_stream=False,
                      max_tokens=None, system=SYSTEM, return_reasoning=False):
    """Tool-use loop for any OpenAI-compatible inference endpoint.

    Set base_url in models.yaml (e.g. https://api.together.ai/v1, http://localhost:11434/v1).
    For keyless local servers (Ollama) omit api_key_env in models.yaml — 'nokey' is passed here.
    Set use_stream: true in models.yaml for providers that require streaming (e.g. Qwen3.7-Max
    on Together.ai). Token counts come from the final stream chunk's usage field.

    max_tokens caps the completion, defaulting to OPENAI_COMPAT_MAX_TOKENS. It must be sent
    explicitly: left unset the endpoint's own default applies, which on Together.ai is small
    enough that a reasoning model can spend the whole budget thinking and get cut off mid-answer
    (finish_reason='length', empty answer, turn cap never reached). That is what scored DeepSeek
    V4 Pro and Qwen 3.5 9B at 0% in V4. Override per-model in models.yaml where an endpoint caps
    completions below the default.
    """
    from openai import OpenAI
    # Explicit per-request timeout, and no SDK-level retries: _retry is the only retry layer, so a
    # request that never answers costs at most 6 x 10 minutes instead of compounding both layers.
    client = OpenAI(api_key=api_key or "nokey", base_url=base_url, timeout=600, max_retries=0)
    rec = _blank(model, "openai_compat", condition, run_idx)
    max_toks = max_tokens or OPENAI_COMPAT_MAX_TOKENS
    rec["max_tokens_requested"] = max_toks
    rec["turn_cap"] = turn_cap; rec["temperature_requested"] = temperature
    rec["reasoning_mode"] = f"effort={reasoning_effort}" if reasoning_effort else "off"
    tools = mcp_to_openai(mcp.list_tools())
    rec["trace"].append({"event": "tools_listed", "count": len(tools), "names": [t["function"]["name"] for t in tools][:20]})
    messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    t_start = time.perf_counter()
    streamed_reasoning = [""]  # reasoning_content of the latest streamed response

    def _call_streaming(base):
        """Stream response, reassemble content + tool calls, return (message_dict, usage, finish_reason)."""
        chunks = list(iter_beat(_retry(lambda: client.chat.completions.create(
            **base, stream=True, stream_options={"include_usage": True}))))
        content = ""; thinking = ""; listed = False; tcs = {}; finish = None; usage = None
        streamed_reasoning[0] = ""
        if chunks:
            _served_by(rec, getattr(chunks[0], "model", None))
        for chunk in chunks:
            if chunk.usage:
                usage = chunk.usage
            if not chunk.choices:
                continue
            d = chunk.choices[0].delta; finish = chunk.choices[0].finish_reason or finish
            streamed_reasoning[0] += (getattr(d, "model_extra", None) or {}).get("reasoning_content") or ""
            if isinstance(d.content, list):
                # Mistral reasoning models stream content as a list of {"type": "thinking"|"text"} parts
                listed = True
                for part in d.content:
                    part = part if isinstance(part, dict) else getattr(part, "__dict__", {})
                    if part.get("type") == "text":
                        content += part.get("text") or ""
                    elif part.get("type") == "thinking":
                        th = part.get("thinking")
                        thinking += "".join((x.get("text", "") if isinstance(x, dict) else str(x)) for x in th) \
                            if isinstance(th, list) else (th or "")
            elif d.content:
                content += d.content
            for tc in (d.tool_calls or []):
                e = tcs.setdefault(tc.index, {"id": tc.id or "", "name": "", "arguments": ""})
                if tc.id: e["id"] = tc.id
                if tc.function:
                    if tc.function.name: e["name"] += tc.function.name
                    if tc.function.arguments: e["arguments"] += tc.function.arguments
        tool_calls = [{"id": e["id"], "type": "function",
                       "function": {"name": e["name"], "arguments": e["arguments"]}}
                      for e in tcs.values()] if tcs else None
        if finish is None:
            # A completed stream always carries a finish_reason; without one the connection dropped
            # mid-response. The message names "connection" so _retry treats it as transient.
            raise ConnectionError("stream ended without a finish_reason (connection dropped)")
        if listed:
            # Same shape the non-streaming path receives, so _text_and_thinking and the next request
            # handle it identically.
            content = ([{"type": "thinking", "thinking": [{"type": "text", "text": thinking}]}] if thinking else []) \
                + [{"type": "text", "text": content}]
        return content, tool_calls, usage, finish

    def create(msgs):
        base = dict(model=model, messages=msgs, tools=tools, tool_choice="auto")
        if reasoning_effort:
            base["reasoning_effort"] = reasoning_effort
        # Drop temperature or max_tokens only when the API's error names that parameter (an endpoint
        # that rejects max_tokens, or caps it below ours); any other error is raised.
        extra = {"max_tokens": max_toks}
        if temperature is not None:
            extra["temperature"] = temperature
        while True:
            try:
                if use_stream:
                    r = _retry(lambda: _call_streaming({**base, **extra}))
                else:
                    r = _retry(lambda: client.chat.completions.create(**base, **extra))
                rec["temperature_applied"] = extra.get("temperature", "provider_default")
                rec["max_tokens_applied"] = extra.get("max_tokens", "provider_default")
                return r
            except Exception as e:
                msg = str(e).lower()
                if "max_tokens" in extra and ("max_tokens" in msg or "max_completion_tokens" in msg):
                    extra.pop("max_tokens")
                elif "temperature" in extra and "temperature" in msg:
                    extra.pop("temperature")
                else:
                    raise

    try:
        for turn in range(1, turn_cap + 1):
            rec["turns"] = turn
            t0 = time.perf_counter(); resp = create(messages); rec["model_time_s"] += time.perf_counter() - t0
            if use_stream:
                content, tool_calls_raw, u, finish_reason = resp
                reasoning_text = streamed_reasoning[0]
            else:
                msg = resp.choices[0].message; finish_reason = resp.choices[0].finish_reason
                _served_by(rec, getattr(resp, "model", None))
                content = msg.content; tool_calls_raw = None; u = resp.usage
                reasoning_text = (getattr(msg, "model_extra", None) or {}).get("reasoning_content")
                if msg.tool_calls:
                    tool_calls_raw = [{"id": tc.id, "type": "function",
                                       "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                                      for tc in msg.tool_calls]
            pt = int(getattr(u, "prompt_tokens", 0) or 0); ct = int(getattr(u, "completion_tokens", 0) or 0)
            cached = int(getattr(getattr(u, "prompt_tokens_details", None), "cached_tokens", 0) or 0)
            reason = int(getattr(getattr(u, "completion_tokens_details", None), "reasoning_tokens", 0) or 0)
            rec["uncached_input"] += pt - cached; rec["cached_input"] += cached
            rec["output"] += ct; rec["reasoning"] += reason
            rec["raw_total"] += int(getattr(u, "total_tokens", 0) or 0)
            _usage(rec, pt, pt - cached, cached, ct, reason)
            rec["stop_reason"] = finish_reason
            if not tool_calls_raw:
                rec["final_answer"], th = _text_and_thinking(content); rec["thinking_chars"] += th; break
            turn_msg = {"role": "assistant", "content": content, "tool_calls": tool_calls_raw}
            if return_reasoning and reasoning_text:
                # Some chat templates (Reflection Beam) reject an assistant turn without its reasoning.
                turn_msg["reasoning_content"] = reasoning_text
            messages.append(turn_msg)
            for tc in tool_calls_raw:
                rec["tool_calls"] += 1
                try:
                    args = json.loads(tc["function"]["arguments"] or "{}")
                except Exception:
                    args = {}
                fn = tc["function"]["name"]; tc_id = tc["id"]
                t1 = time.perf_counter(); result = mcp.call_tool(fn, args); dt = time.perf_counter() - t1; rec["mcp_time_s"] += dt
                body = _tool_text(mcp, fn, result)
                rec["trace"].append(_trace_call(turn, fn, args, body, dt))
                messages.append({"role": "tool", "tool_call_id": tc_id, "content": body})
            if turn == turn_cap:
                rec["hit_turn_cap"] = True
    except Exception as e:
        rec["error"] = str(e)[:400]; rec["error_class"] = type(e).__name__
    rec["wall_s"] = round(time.perf_counter() - t_start, 2)
    rec["model_time_s"] = round(rec["model_time_s"], 2); rec["mcp_time_s"] = round(rec["mcp_time_s"], 2)
    return rec


# ---------- Grok (xAI, OpenAI-compatible chat completions) ----------
def run_grok(model, mcp, prompt, condition, run_idx, api_key, turn_cap=12, reasoning_effort=None, temperature=None, system=SYSTEM):
    from openai import OpenAI
    client = OpenAI(api_key=api_key, base_url="https://api.x.ai/v1")
    rec = _blank(model, "xai", condition, run_idx)
    rec["turn_cap"] = turn_cap; rec["temperature_requested"] = temperature
    rec["reasoning_mode"] = f"effort={reasoning_effort}" if reasoning_effort else "off"
    tools = mcp_to_openai(mcp.list_tools())
    rec["trace"].append({"event": "tools_listed", "count": len(tools), "names": [t["function"]["name"] for t in tools][:20]})
    messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    t_start = time.perf_counter()

    def create(msgs):
        base = dict(model=model, messages=msgs, tools=tools, tool_choice="auto")
        if reasoning_effort:
            base["reasoning_effort"] = reasoning_effort
        # drop temperature only when the API's error names it; any other error is raised
        extra = {"temperature": temperature} if temperature is not None else {}
        while True:
            try:
                r = _retry(lambda: client.chat.completions.create(**base, **extra))
                rec["temperature_applied"] = extra.get("temperature", "provider_default")
                return r
            except Exception as e:
                if "temperature" in extra and "temperature" in str(e).lower():
                    extra.pop("temperature")
                else:
                    raise

    try:
        for turn in range(1, turn_cap + 1):
            rec["turns"] = turn
            t0 = time.perf_counter(); resp = create(messages); rec["model_time_s"] += time.perf_counter() - t0
            _served_by(rec, getattr(resp, "model", None))
            u = resp.usage
            pt = int(getattr(u, "prompt_tokens", 0) or 0); ct = int(getattr(u, "completion_tokens", 0) or 0)
            cached = int(getattr(getattr(u, "prompt_tokens_details", None), "cached_tokens", 0) or 0)
            reason = int(getattr(getattr(u, "completion_tokens_details", None), "reasoning_tokens", 0) or 0)
            rec["uncached_input"] += pt - cached; rec["cached_input"] += cached; rec["output"] += ct; rec["reasoning"] += reason
            rec["raw_total"] += int(getattr(u, "total_tokens", 0) or 0)
            _usage(rec, pt, pt - cached, cached, ct, reason)
            msg = resp.choices[0].message; rec["stop_reason"] = resp.choices[0].finish_reason
            if not msg.tool_calls:
                rec["final_answer"] = msg.content or ""; break
            messages.append({"role": "assistant", "content": msg.content, "tool_calls": [
                {"id": tc.id, "type": "function", "function": {"name": tc.function.name, "arguments": tc.function.arguments}} for tc in msg.tool_calls]})
            for tc in msg.tool_calls:
                rec["tool_calls"] += 1
                try:
                    args = json.loads(tc.function.arguments or "{}")
                except Exception:
                    args = {}
                t1 = time.perf_counter(); result = mcp.call_tool(tc.function.name, args); dt = time.perf_counter() - t1; rec["mcp_time_s"] += dt
                body = _tool_text(mcp, tc.function.name, result)
                rec["trace"].append(_trace_call(turn, tc.function.name, args, body, dt))
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": body})
            if turn == turn_cap:
                rec["hit_turn_cap"] = True
    except Exception as e:
        rec["error"] = str(e)[:400]; rec["error_class"] = type(e).__name__
    rec["wall_s"] = round(time.perf_counter() - t_start, 2)
    rec["model_time_s"] = round(rec["model_time_s"], 2); rec["mcp_time_s"] = round(rec["mcp_time_s"], 2)
    return rec
