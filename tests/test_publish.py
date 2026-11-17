"""publish_runs.py: product-name replacement keeps case, reaches dict keys, and is caught by the leak check."""
import os, sys, tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import publish_runs as P  # noqa: E402


def _red(lines):
    with tempfile.NamedTemporaryFile("w", suffix=".names", delete=False) as f:
        f.write("\n".join(lines))
    try:
        return P.Redactor({}, set(), set(), P.load_names(f.name))
    finally:
        os.unlink(f.name)


def test_case_kept():
    red = _red(["Acmeforce = CRM", "AQL = CRM", "aObject = Object"])
    assert red("Acmeforce schema") == "CRM schema"
    assert red("acmeforce") == "crm"
    assert red("ACMEFORCE") == "CRM"
    assert red("aqlQuery_crm") == "crmQuery_crm"
    assert red("an AQL query") == "an CRM query"
    assert red("listRecentAobjectRecords") == "listRecentObjectRecords"


def test_keys_scrubbed_and_leak_check():
    red = _red(["aObject = Object"])
    out = P.scrub({"aobject-name": "aObject", "query": "SELECT 1"}, red)
    assert out == {"object-name": "Object", "query": "SELECT 1"}
    assert red.leaks("still says aObject") == ["product name"]
    assert red.leaks("clean") == []


def test_longest_name_first():
    red = _red(["Acme = X", "AcmeCloud = Y"])
    assert red("AcmeCloud and Acme") == "Y and X"
