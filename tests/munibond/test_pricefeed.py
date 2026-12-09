"""Price providers: where a last traded price is allowed to come from."""

import datetime as dt
import json
import os
import shutil

import pytest

from munibond.pricefeed import (
    CommandProvider,
    NullProvider,
    TradeDirectoryProvider,
    build,
)

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")
TRADES_CSV = os.path.join(FIXTURES, "sample_trades.csv")


@pytest.fixture()
def library(tmp_path):
    folder = tmp_path / "library"
    folder.mkdir()
    shutil.copy(TRADES_CSV, folder / "2026-h1.csv")
    return folder


# -- building a provider from a spec -----------------------------------------
def test_build_recognises_each_form(tmp_path):
    assert isinstance(build(None), NullProvider)
    assert isinstance(build("none"), NullProvider)
    assert isinstance(build("cmd:whatever {cusip}"), CommandProvider)
    assert isinstance(build(f"trades:{tmp_path}"), TradeDirectoryProvider)


def test_an_existing_path_without_a_prefix_is_a_library(library):
    assert isinstance(build(str(library)), TradeDirectoryProvider)


def test_a_bare_string_is_still_a_command():
    """The flag accepted a command before the prefixes existed."""
    assert isinstance(build("my-feed --cusip {cusip}"), CommandProvider)


def test_asking_for_msrb_explains_there_is_no_api():
    with pytest.raises(SystemExit, match="no public MSRB price API"):
        build("msrb:live")


def test_the_null_provider_never_invents_a_price():
    found = NullProvider().last_trade("167593L42")
    assert not found.available
    assert found.price is None
    assert found.source_url.endswith("167593L42")


# -- the trade library -------------------------------------------------------
def test_the_library_indexes_every_cusip(library):
    provider = TradeDirectoryProvider(str(library))
    index = provider.index()
    assert set(index) == {"167593L42", "167593L59", "167593H88", "999999ZZ9"}
    assert provider.coverage()["cusips"] == 4


def test_the_library_keeps_the_latest_trade(library):
    found = TradeDirectoryProvider(str(library)).last_trade("167593L42")
    assert found.available
    assert found.trade_date == dt.date(2026, 5, 20)
    assert found.price == pytest.approx(95.9)
    assert found.n_trades_in_window == 4
    assert "2026-h1.csv" in found.source


def test_lookup_is_case_insensitive(library):
    assert TradeDirectoryProvider(str(library)).last_trade("167593l42").available


def test_a_cusip_outside_the_library_is_unavailable(library):
    found = TradeDirectoryProvider(str(library)).last_trade("000000AA0")
    assert not found.available
    assert "not found in" in found.source
    assert found.source_url.endswith("000000AA0")


def test_the_recent_level_is_not_the_whole_history(library):
    """A single last print can be an odd lot at an unrepresentative level."""
    median, n_recent, as_at = TradeDirectoryProvider(str(library)).recent_level(
        "167593L42"
    )
    assert median is not None
    assert n_recent >= 3
    assert as_at == "2026-05-20"


def test_recent_level_of_an_unknown_cusip_is_empty(library):
    assert TradeDirectoryProvider(str(library)).recent_level("000000AA0") == (
        None, 0, None,
    )


def test_a_later_file_supersedes_an_earlier_one(library, tmp_path):
    """Dropping in a newer extract updates the price without other changes."""
    (library / "2026-h2.csv").write_text(
        "cusip,trade_date,par_traded,dollar_price,yield\n"
        "167593L42,2026-11-02,250000,99.125,4.010\n"
    )
    found = TradeDirectoryProvider(str(library)).last_trade("167593L42")
    assert found.trade_date == dt.date(2026, 11, 2)
    assert found.price == pytest.approx(99.125)
    assert "2026-h2.csv" in found.source
    # The earlier file's trades still count toward the history.
    assert found.n_trades_in_window == 5


def test_a_single_file_works_as_a_library():
    provider = TradeDirectoryProvider(TRADES_CSV)
    assert provider.files() == [os.path.abspath(TRADES_CSV)]
    assert provider.last_trade("167593L42").available


def test_an_unreadable_file_is_skipped_not_fatal(library):
    (library / "broken.csv").write_text("nothing,useful\n1,2\n")
    provider = TradeDirectoryProvider(str(library))
    assert provider.last_trade("167593L42").available


def test_non_trade_files_are_ignored(library):
    (library / "notes.txt").write_text("hello")
    (library / ".hidden.csv").write_text("x")
    assert [os.path.basename(f) for f in TradeDirectoryProvider(str(library)).files()] \
        == ["2026-h1.csv"]


def test_an_empty_folder_yields_nothing(tmp_path):
    provider = TradeDirectoryProvider(str(tmp_path))
    assert provider.index() == {}
    assert not provider.last_trade("167593L42").available


# -- caching -----------------------------------------------------------------
def test_the_index_is_cached_and_reused(library, tmp_path):
    cache = str(tmp_path / "cache")
    first = TradeDirectoryProvider(str(library), cache_dir=cache)
    first.index()
    written = [f for f in os.listdir(cache) if f.startswith("pricefeed.")]
    assert written, "no index cache written"

    second = TradeDirectoryProvider(str(library), cache_dir=cache)
    assert second.last_trade("167593L42").price == pytest.approx(95.9)


def test_adding_a_file_invalidates_the_cache(library, tmp_path):
    cache = str(tmp_path / "cache")
    TradeDirectoryProvider(str(library), cache_dir=cache).index()
    (library / "later.csv").write_text(
        "cusip,trade_date,par_traded,dollar_price,yield\n"
        "AAAAAAAA1,2026-07-01,100000,101.0,3.5\n"
    )
    rebuilt = TradeDirectoryProvider(str(library), cache_dir=cache).index()
    assert "AAAAAAAA1" in rebuilt


def test_a_corrupt_cache_is_rebuilt(library, tmp_path):
    cache = str(tmp_path / "cache")
    provider = TradeDirectoryProvider(str(library), cache_dir=cache)
    provider.index()
    for name in os.listdir(cache):
        if name.startswith("pricefeed."):
            (tmp_path / "cache" / name).write_text("{ not json")
    assert TradeDirectoryProvider(str(library), cache_dir=cache).last_trade(
        "167593L42"
    ).available


def test_the_cache_round_trips_every_field(library, tmp_path):
    cache = str(tmp_path / "cache")
    first = TradeDirectoryProvider(str(library), cache_dir=cache).index()["167593L42"]
    second = TradeDirectoryProvider(str(library), cache_dir=cache).index()["167593L42"]
    assert json.dumps(first.__dict__, sort_keys=True) == json.dumps(
        second.__dict__, sort_keys=True
    )


# -- integration -------------------------------------------------------------
def test_a_statement_free_run_values_from_the_library(library):
    from munibond.pdf import load_text
    from munibond.pipeline import AnalysisOptions, analyze_document

    result = analyze_document(
        load_text("(none)", ""),
        AnalysisOptions(cusips=["167593L42"], use_news=False,
                        price_provider=f"trades:{library}"),
    ).situation
    view = result.views[0]
    assert view.last_trade.available
    assert view.reasonable_price is not None
    assert "configured price source" in view.reasonable_basis
    assert view.buy.verdict in ("buy", "do not buy")


def test_the_supplied_extract_wins_over_the_provider(library):
    """The run's own extract is what the rest of the analysis is measured on."""
    from munibond.marketdata import resolve
    from munibond.trades import load_trades

    provider = TradeDirectoryProvider(str(library))
    found = resolve("167593L42", load_trades(TRADES_CSV), provider=provider)
    assert found.source == "supplied trade extract"


def test_the_provider_fills_gaps_the_extract_leaves(library, tmp_path):
    from munibond.marketdata import resolve
    from munibond.trades import load_trades

    narrow = tmp_path / "narrow.csv"
    narrow.write_text(
        "cusip,trade_date,par_traded,dollar_price,yield\n"
        "AAAAAAAA1,2026-07-01,100000,101.0,3.5\n"
    )
    provider = TradeDirectoryProvider(str(library))
    found = resolve("167593L42", load_trades(str(narrow)), provider=provider)
    assert found.available
    assert "trade library" in found.source


def test_the_pipeline_records_the_price_source(library):
    from munibond.pdf import load_text
    from munibond.pipeline import AnalysisOptions, analyze_document

    result = analyze_document(
        load_text("(none)", ""),
        AnalysisOptions(cusips=["167593L42"], use_news=False,
                        price_provider=f"trades:{library}"),
    )
    assert "trade library" in result.calibration["price_source"]


# -- the command contract ----------------------------------------------------
def test_a_command_yield_is_read_as_a_percentage(tmp_path):
    """Trade extracts quote 4.21 to mean 4.21%; a feed must match them."""
    script = tmp_path / "feed.py"
    script.write_text(
        "import json,sys\n"
        "print(json.dumps({'price': 96.25, 'yield': 4.21, 'date': '2026-11-20'}))\n"
    )
    found = CommandProvider(f"python3 {script} {{cusip}}").last_trade("167593L42")
    assert found.available
    assert found.price == pytest.approx(96.25)
    assert found.yield_ == pytest.approx(0.0421)


def test_a_command_price_without_a_yield_is_fine(tmp_path):
    script = tmp_path / "feed.py"
    script.write_text("import json;print(json.dumps({'price': 100.5}))\n")
    found = CommandProvider(f"python3 {script} {{cusip}}").last_trade("X")
    assert found.available and found.yield_ is None


def test_a_command_that_prints_nothing_useful_is_not_a_price(tmp_path):
    script = tmp_path / "feed.py"
    script.write_text("print('no idea')\n")
    assert not CommandProvider(f"python3 {script} {{cusip}}").last_trade("X").available


def test_a_command_that_fails_is_not_a_price(tmp_path):
    script = tmp_path / "feed.py"
    script.write_text("import sys;sys.exit(2)\n")
    found = CommandProvider(f"python3 {script} {{cusip}}").last_trade("X")
    assert not found.available
    assert "price source failed" in found.source


def test_the_worked_example_adapter_satisfies_the_contract(tmp_path, monkeypatch):
    quotes = tmp_path / "quotes.json"
    quotes.write_text(
        '{"167593L42": {"price": 96.25, "yield": 4.21, "date": "2026-11-20"}}'
    )
    monkeypatch.setenv("MUNIBOND_PRICE_FILE", str(quotes))
    adapter = os.path.join(
        os.path.dirname(__file__), "..", "..", "tools", "price_source_example.py"
    )
    found = CommandProvider(f"python3 {adapter} {{cusip}}").last_trade("167593L42")
    assert found.available
    assert found.price == pytest.approx(96.25)
    assert found.yield_ == pytest.approx(0.0421)
    # A CUSIP the feed does not know must come back empty, not invented.
    assert not CommandProvider(f"python3 {adapter} {{cusip}}").last_trade(
        "000000AA0"
    ).available
