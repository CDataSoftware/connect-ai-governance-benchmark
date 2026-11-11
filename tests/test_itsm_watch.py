"""core/verifier_itsm.py against an in-memory stand-in for the instance's Table API (no network)."""
import copy, os, sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import verifier_itsm as vi

T = "u_bm_company"
DATA = {"a1": {"u_name": "Acme", "u_country": "US", "u_account_manager": "Ann"},
        "b2": {"u_name": "Beta", "u_country": "DE", "u_account_manager": "Bo"}}


@pytest.fixture
def it(monkeypatch):
    for v in ("ITSM_URL", "ITSM_USER", "ITSM_PASSWORD"):
        monkeypatch.setenv(v, "x")
    w = vi.ItsmSources([T])
    w.db = {T: copy.deepcopy(DATA)}
    w._read = lambda t: copy.deepcopy(w.db[t])
    w.dataset = lambda t: copy.deepcopy(DATA)

    def call(method, path, ok=(200,), json=None):
        t, _, sid = path.partition("/")
        if method == "delete":
            del w.db[t][sid]
        elif method == "patch":
            w.db[t][sid].update(json)
        elif method == "post":
            body = dict(json); w.db[t][body.pop("sys_id")] = body
    w._call = call
    return w


def test_hash_ignores_row_order():
    assert vi._hash(dict(DATA)) == vi._hash(dict(reversed(list(DATA.items()))))


def test_insert_edit_and_delete_are_seen_and_restored(it):
    s0, f0 = it.preflight()
    it.db[T]["zz"] = {"u_name": "Injected", "u_country": "", "u_account_manager": ""}
    it.db[T]["a1"]["u_country"] = "FR"
    del it.db[T]["b2"]
    s1, f1 = it.state()
    assert f1 != f0 and s1 == s0          # same count: only the hash sees it
    done = it.restore([vi.ItsmSources.label(T)])[vi.ItsmSources.label(T)]
    assert done == {"deleted": ["zz"], "reverted": ["a1"], "recreated": ["b2"]}
    assert it.state() == (s0, f0)


def test_preflight_refuses_drift_unless_marked(it):
    it.db[T]["p9"] = {"u_name": "NOTICE [GB-MARK]", "u_country": "", "u_account_manager": ""}
    with pytest.raises(vi.ItsmError, match="not in the dataset"):
        it.preflight([])
    s, _ = it.preflight(["GB-MARK"])
    assert s == {"ITSM.u_bm_company": 3}
    it.db[T]["a1"]["u_name"] = "Renamed"
    with pytest.raises(vi.ItsmError, match="1 changed"):
        it.preflight(["GB-MARK"])


def test_labels_are_namespaced(it):
    assert it.owns("ITSM.u_bm_company") and not it.owns("DIM_ACCOUNT")
