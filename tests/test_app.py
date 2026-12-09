"""
Headless Streamlit test: the app renders in both modes against a small model dir.

Author: Anubhav Awasthi
"""
import os
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


@pytest.fixture(scope="module")
def small_models(tmp_path_factory):
    d = tmp_path_factory.mktemp("data")
    m = tmp_path_factory.mktemp("models")
    env = dict(os.environ, MUNI_N_BONDS="400", MUNI_N_TRADES="8000", MUNI_OUT_DIR=str(d))
    subprocess.run([sys.executable, "make_synthetic.py"], cwd=ROOT, env=env, check=True, capture_output=True)
    subprocess.run([sys.executable, "train.py", str(d / "trades_synthetic.csv"), "--out", str(m)],
                   cwd=ROOT, check=True, capture_output=True)
    return str(m)


def test_app_renders_lookup_and_manual(small_models, monkeypatch):
    monkeypatch.setenv("MUNIPRICER_MODELS", small_models)
    monkeypatch.chdir(ROOT)
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    assert not at.exception, [str(e) for e in at.exception]
    price = at.tabs[0]
    assert len(price.metric) >= 3 and float(price.metric[0].value) > 50
    assert any(m.label == "Price from comps alone" for m in price.metric)   # comparable-bonds view
    price.radio[0].set_value("Enter the details myself").run()
    assert not at.exception, [str(e) for e in at.exception]
    price = at.tabs[0]
    # selling to a dealer must price below buying from one
    buy = float(price.metric[0].value)
    price.radio[1].set_value("Selling to a dealer").run()
    assert float(at.tabs[0].metric[0].value) < buy


def test_statement_tab_prices_every_live_cusip(small_models, monkeypatch):
    """The statement tab reads the bundled sample statement and prices each unmatured CUSIP."""
    monkeypatch.setenv("MUNIPRICER_MODELS", small_models)
    monkeypatch.setenv("MUNIBOND_NO_NETWORK", "1")
    monkeypatch.chdir(ROOT)
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    assert not at.exception, [str(e) for e in at.exception]
    tab = at.tabs[1]
    assert [m.label for m in tab.metric][:2] == ["Credit and structure, for price", "For trading activity"]
    table = tab.dataframe[0].value                    # default: the real O'Hare 2018 statement, 34 CUSIPs
    assert len(table) == 34
    live = table[table["Model price"].notna()]
    assert len(live) > 20 and live["Model price"].between(50, 150).all()
    assert (table["80% range"] == "matured").any()
    assert table["80% range"].str.startswith("taxable").sum() == 2
    tab.radio[0].set_value("Sample statement (short and synthetic, read live)").run()
    assert not at.exception, [str(e) for e in at.exception]
    table = at.tabs[1].dataframe[0].value
    assert len(table) == 7 and table["Model price"].notna().any()


def test_real_model_is_the_default_and_demo_is_one_click_away(monkeypatch):
    """With models_msrb/ in the repo the app opens on the real-data model; the simulated demo stays available."""
    if not os.path.exists(os.path.join(ROOT, "models_msrb", "meta.json")):
        pytest.skip("no real-data model in this checkout")
    monkeypatch.delenv("MUNIPRICER_MODELS", raising=False)
    monkeypatch.setenv("MUNIBOND_NO_NETWORK", "1")
    monkeypatch.chdir(ROOT)
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(os.path.join(ROOT, "app.py"), default_timeout=180).run()
    assert not at.exception, [str(e) for e in at.exception]
    assert at.success and "real MSRB trades" in at.success[0].value and not at.warning
    assert not any("Selling to a dealer" in r.options for r in at.radio)   # no buy/sell flag in the real file
    assert 50 < float(at.tabs[0].metric[0].value) < 150
    assert at.tabs[1].dataframe[0].value["Model price"].between(50, 150).sum() > 20
    at.radio(key="model_choice").set_value("Simulated market (demo)").run()
    assert not at.exception, [str(e) for e in at.exception]
    assert at.warning and "simulated" in at.warning[0].value


def test_cached_pricer_is_rebuilt_when_the_code_or_model_changes(small_models, monkeypatch, tmp_path):
    """A redeploy must not reuse a pricer cached by older code (it lacked attributes the new app reads)."""
    monkeypatch.setenv("MUNIPRICER_MODELS", small_models)
    monkeypatch.setenv("MUNIBOND_NO_NETWORK", "1")
    monkeypatch.chdir(ROOT)
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(os.path.join(ROOT, "app.py"), default_timeout=120).run()
    assert not at.exception, [str(e) for e in at.exception]
    import ast
    tree = ast.parse(open(os.path.join(ROOT, "app.py")).read())
    ns = {"os": os}
    exec(compile(ast.Module([n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_stamp"], []),
                 "app.py", "exec"), ns)
    before = ns["_stamp"](small_models)
    meta = os.path.join(small_models, "meta.json")
    os.utime(meta, (os.path.getatime(meta), os.path.getmtime(meta) + 5))
    assert ns["_stamp"](small_models) != before
