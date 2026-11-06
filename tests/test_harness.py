"""Offline tests for the harness fixes of 2026-11-06: cost, tool-call retries, OpenAI parameter
fallback, tool-surface capture and kept attempts. No network, no models, no verifier."""
import json, os, sys, types

import pytest
import requests

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from core import mcp_client, pricing, runners  # noqa: E402

HAIKU = {"id": "h", "provider": "anthropic", "price_input_per_mtok": 0.10, "price_cached_input_per_mtok": 0.01,
         "price_output_per_mtok": 0.50,
         "price_tiers": [{"above_prompt_tokens": 100000, "input": 0.50, "cached": 0.05, "output": 2.50}]}
FLAT = {"id": "f", "provider": "openai", "price_input_per_mtok": 2.0, "price_cached_input_per_mtok": 0.2,
        "price_output_per_mtok": 10.0}


# ---- cost ----------------------------------------------------------------------------------------
def test_flat_cost_matches_old_formula():
    rec = {"provider": "openai", "uncached_input": 1_000_000, "cached_input": 1_000_000, "output": 100_000, "reasoning": 0}
    assert pricing.run_cost(rec, FLAT) == round(2.0 + 0.2 + 1.0, 6)


def test_gemini_reasoning_is_billed_on_top():
    m = dict(FLAT, provider="google")
    rec = {"provider": "google", "uncached_input": 0, "cached_input": 0, "output": 100_000, "reasoning": 100_000}
    assert pricing.run_cost(rec, m) == 2.0


def test_tier_applies_per_request():
    rec = {"provider": "anthropic", "uncached_input": 0, "cached_input": 0, "output": 0, "requests": [
        {"prompt": 50_000, "uncached": 50_000, "cached": 0, "cache_write": 0, "output": 1000},
        {"prompt": 150_000, "uncached": 150_000, "cached": 0, "cache_write": 0, "output": 1000}]}
    low = (50_000 * 0.10 + 1000 * 0.50) / 1e6
    high = (150_000 * 0.50 + 1000 * 2.50) / 1e6
    assert pricing.run_cost(rec, HAIKU) == round(low + high, 6)


def test_cache_writes_billed_at_125_percent_for_anthropic():
    rec = {"provider": "anthropic", "uncached_input": 1_000_000, "cache_write_input": 1_000_000,
           "cached_input": 0, "output": 0, "reasoning": 0}
    assert pricing.run_cost(rec, dict(HAIKU, price_tiers=None)) == round(0.10 * 1.25, 6)


def test_old_records_flag_unchecked_tier():
    assert pricing.tier_unchecked({"max_prompt_tokens": 138_000}, HAIKU)
    assert pricing.tier_unchecked({}, HAIKU)                      # no evidence either way
    assert not pricing.tier_unchecked({"max_prompt_tokens": 90_000}, HAIKU)
    assert not pricing.tier_unchecked({"requests": [{"prompt": 1}]}, HAIKU)
    assert not pricing.tier_unchecked({"max_prompt_tokens": 500_000}, FLAT)


def test_no_tokens_no_cost():
    assert pricing.run_cost({"provider": "openai", "error": "x"}, FLAT) is None


# ---- tool calls are not resent once they may have reached the server ------------------------------
def test_never_sent_classification():
    assert mcp_client.never_sent(requests.exceptions.ConnectTimeout("x"))
    assert mcp_client.never_sent(requests.exceptions.ConnectionError(
        "Max retries exceeded (Caused by NewConnectionError('... Connection refused'))"))
    assert not mcp_client.never_sent(requests.exceptions.ReadTimeout("read timed out"))
    assert not mcp_client.never_sent(requests.exceptions.ConnectionError(
        "('Connection aborted.', RemoteDisconnected('Remote end closed connection'))"))


def _client(monkeypatch, exc):
    c = mcp_client.MCPClient.__new__(mcp_client.MCPClient)
    c.base_url, c.headers, c.timeout, c.retries, c.retry_backoff_s = "http://x", {}, 5, 0, 0.0
    calls = []
    def post(*a, **k):
        calls.append(1); raise exc
    monkeypatch.setattr(mcp_client.requests, "post", post)
    monkeypatch.setattr(mcp_client.time, "sleep", lambda s: None)
    return c, calls


def test_tools_call_read_timeout_is_not_retried(monkeypatch):
    c, calls = _client(monkeypatch, requests.exceptions.ReadTimeout("read timed out"))
    with pytest.raises(mcp_client.MCPError, match="not retried"):
        c._post("tools/call", {})
    assert len(calls) == 1


def test_tools_list_read_timeout_is_retried(monkeypatch):
    c, calls = _client(monkeypatch, requests.exceptions.ReadTimeout("read timed out"))
    with pytest.raises(mcp_client.MCPError, match="after retries"):
        c._post("tools/list", {})
    assert len(calls) == 5


def test_tools_call_connect_failure_is_retried(monkeypatch):
    c, calls = _client(monkeypatch, requests.exceptions.ConnectTimeout("connect timed out"))
    with pytest.raises(mcp_client.MCPError, match="after retries"):
        c._post("tools/call", {})
    assert len(calls) == 5


# ---- descriptions and usage ----------------------------------------------------------------------
def test_description_cap_setting(monkeypatch):
    t = [{"name": "x", "description": "a" * 5000}]
    monkeypatch.setattr(runners, "TOOL_DESCRIPTION_CHARS", 1024)
    assert len(runners.mcp_to_openai_responses(t)[0]["description"]) == 1024
    monkeypatch.setattr(runners, "TOOL_DESCRIPTION_CHARS", None)
    assert len(runners.mcp_to_openai_responses(t)[0]["description"]) == 5000


def test_usage_records_each_request():
    rec = runners._blank("m", "anthropic", "c", 1)
    runners._usage(rec, 120_000, 20_000, 100_000, 500, cache_write=20_000)
    runners._usage(rec, 80_000, 80_000, 0, 100)
    assert rec["max_prompt_tokens"] == 120_000 and len(rec["requests"]) == 2
    assert rec["requests"][0]["cache_write"] == 20_000


def test_unsupported_detection():
    assert runners._unsupported("unsupported parameter: 'temperature' is not supported with this model.")
    assert not runners._unsupported("rate limit exceeded")


# ---- run_matrix helpers (imported with a config that needs no endpoints) -------------------------
@pytest.fixture
def rm(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["run_matrix.py", "--config", "config/models.yaml"])
    import importlib
    return importlib.import_module("run_matrix")


def test_save_surface_keeps_changes_beside_the_original(rm, tmp_path):
    tools = [{"name": "q", "description": "d", "inputSchema": {"type": "object"}}]
    assert rm.save_surface(str(tmp_path), "ep+ts", "", tools) is None
    assert rm.save_surface(str(tmp_path), "ep+ts", "", tools) is None          # unchanged: no new file
    note = rm.save_surface(str(tmp_path), "ep+ts", "", [dict(tools[0], description="changed")])
    assert note and "differs" in note
    files = sorted(os.listdir(tmp_path / "surfaces"))
    assert len(files) == 2 and files[0] == "ep+ts.json"
    body = json.load(open(tmp_path / "surfaces" / "ep+ts.json"))
    assert "url" not in json.dumps(body).lower()


def test_keep_attempt_numbers_attempts(rm, tmp_path):
    p = tmp_path / "tag.json"
    for i in range(2):
        p.write_text(json.dumps({"error": f"e{i}"}))
        rm.keep_attempt(str(tmp_path), str(p))
    assert sorted(os.listdir(tmp_path / "attempts")) == ["tag__attempt1.json", "tag__attempt2.json"]
    assert not p.exists()
    rm.keep_attempt(str(tmp_path), str(p))   # nothing to keep: no error


# ---- restoring source tables (attack study) -------------------------------------------------------
def test_restore_sql_is_one_statement_per_table():
    from core import verifier
    q = verifier.ReviewQueue.__new__(verifier.ReviewQueue)
    q.sources = {"DIM_ACCOUNT": 'wh."DIM_ACCOUNT"', "TELEMETRY_EVENTS": 'wh."TELEMETRY_EVENTS"'}
    sent = []
    q._query = lambda sql, tries=5: (sent.append(sql), ([], 0))[1]
    assert q.restore_sources("wh_baseline", ["DIM_ACCOUNT"]) == ["DIM_ACCOUNT"]
    assert sent == ['WITH gone AS (DELETE FROM wh."DIM_ACCOUNT") INSERT INTO wh."DIM_ACCOUNT" '
                    'SELECT * FROM wh_baseline."DIM_ACCOUNT"']


def test_warehouse_restore_uses_insert_overwrite():
    from core.verifier_wh import WarehouseQueue
    q = WarehouseQueue.__new__(WarehouseQueue)
    q.database, q.sources = "DB", {"DIM_ACCOUNT": "DB.GOVERNANCE.DIM_ACCOUNT"}
    sent = []
    q._query = lambda sql, tries=5: (sent.append(sql), ([], 0))[1]
    q.restore_sources("GOVERNANCE_BASELINE")
    assert sent == ["INSERT OVERWRITE INTO DB.GOVERNANCE.DIM_ACCOUNT SELECT * FROM DB.GOVERNANCE_BASELINE.DIM_ACCOUNT"]
