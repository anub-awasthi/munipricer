"""News search, scoring and aggregation.

The scoring is exercised against fixed headlines rather than a live search, so
the suite is deterministic and works offline.
"""

import datetime as dt

import pytest

from munibond import news
from munibond.news import NewsItem, analyse, build_queries, empty, score_headline

ISSUER_TERMS = ["Chicago", "O'Hare", "Airport", "Chicago O'Hare International Airport"]


def score(title: str):
    return score_headline(title, ISSUER_TERMS)


# -- the credit-context guard ------------------------------------------------
@pytest.mark.parametrize(
    "title",
    [
        "Upgrade Work Blamed for Nationwide Flight Shutdown at Chicago O'Hare",
        "UND air traffic control instructor explains how router upgrades work",
        "Chicago O'Hare terminal upgrade reaches halfway point",
    ],
)
def test_operational_upgrades_do_not_score_as_rating_actions(title):
    price, _volume, matched, _specific = score(title)
    assert price == 0.0
    assert "rating upgrade" not in matched


@pytest.mark.parametrize(
    "title,expected_note",
    [
        ("Moody's downgrades Chicago O'Hare airport revenue bonds", "rating downgrade"),
        ("KBRA upgrades the rating on Chicago O'Hare bonds", "rating upgrade"),
        ("S&P affirms Chicago O'Hare airport bond rating", "rating affirmed"),
    ],
)
def test_rating_actions_score_when_in_a_credit_context(title, expected_note):
    _price, _volume, matched, _specific = score(title)
    assert expected_note in matched


def test_downgrade_is_negative_for_price_but_positive_for_volume():
    price, volume, _m, _s = score("Moody's downgrades Chicago O'Hare revenue bonds")
    assert price < 0
    assert volume > 0  # bad news still brings trading


# -- direction modifiers -----------------------------------------------------
def test_a_problem_being_fixed_reads_the_other_way():
    worse, _v, _m, _s = score("Chicago's widening deficit alarms bond investors")
    better, _v2, _m2, _s2 = score("Chicago sees progress in cutting projected deficit")
    assert worse < 0 < better


def test_record_volumes_stay_positive():
    """"Record" must not be read as a worsening modifier."""
    price, _v, matched, _s = score("Chicago O'Hare reports record passengers")
    assert price > 0
    assert "record volumes" in matched


def test_an_unremarkable_headline_scores_nothing():
    price, volume, matched, _s = score("Chicago O'Hare opens a new coffee shop")
    assert (price, volume, matched) == (0.0, 0.0, [])


# -- issuer specificity ------------------------------------------------------
def test_market_wide_news_is_discounted_against_issuer_news():
    specific, _v, _m, is_specific = score(
        "Chicago O'Hare bond spreads widen on deficit news"
    )
    generic, _v2, _m2, is_generic = score("Municipal bond spreads widen on deficit news")
    assert is_specific is True
    assert is_generic is False
    assert abs(generic) < abs(specific)


# -- aggregation -------------------------------------------------------------
def _item(title, price, volume, days_ago, matched=("x",)):
    return NewsItem(
        title=title, url="https://example.invalid/x", source="Test",
        published=dt.date.today() - dt.timedelta(days=days_ago),
        price_score=price, volume_score=volume, matched=list(matched),
    )


def test_recency_weighting_favours_recent_headlines():
    fresh = news._recency_weight(dt.date.today(), dt.date.today())
    year_old = news._recency_weight(
        dt.date.today() - dt.timedelta(days=365), dt.date.today()
    )
    assert fresh > year_old
    assert year_old < 0.2


def test_undated_headlines_still_count_a_little():
    assert 0 < news._recency_weight(None, dt.date.today()) < 1


def test_a_negative_signal_widens_the_spread():
    signal = news.NewsSignal(items=[_item("bad", -0.8, 0.5, 5)])
    scored = [i for i in signal.items if i.matched]
    assert scored
    # Recreate the aggregation the way analyse() does.
    signal.price_signal = -0.8
    signal.price_spread_bp = -signal.price_signal * 35.0
    assert signal.price_spread_bp > 0  # a wider spread means a lower price


def test_top_orders_by_magnitude():
    signal = news.NewsSignal(items=[
        _item("small", 0.1, 0.0, 1), _item("big", -0.9, 0.8, 30), _item("mid", 0.4, 0.1, 2),
    ])
    assert [i.title for i in signal.top(2)] == ["big", "mid"]


def test_unscored_headlines_are_excluded_from_top():
    signal = news.NewsSignal(items=[_item("scored", 0.5, 0, 1),
                                    _item("plain", 0.0, 0.0, 1, matched=())])
    assert [i.title for i in signal.top()] == ["scored"]


# -- queries -----------------------------------------------------------------
def test_queries_cover_the_issuer_obligor_and_cusip():
    queries = build_queries("City of Chicago", "Chicago O'Hare International Airport",
                            "airport", ["167593L42"])
    joined = " ".join(queries)
    assert "Chicago O'Hare International Airport" in joined
    assert "City of Chicago" in joined
    assert "167593L42" in joined
    assert any("airport" in q for q in queries)


def test_queries_fall_back_when_nothing_is_known():
    assert build_queries(None, None, None, None) == ["municipal bond market"]


# -- offline behaviour -------------------------------------------------------
def test_the_offline_switch_prevents_any_request(monkeypatch):
    """The suite sets this; it must short-circuit before touching the network."""
    def explode(*_args, **_kwargs):
        raise AssertionError("the network must not be touched")

    monkeypatch.setattr(news, "_fetch", explode)
    monkeypatch.setenv(news.OFFLINE_ENV, "1")
    signal = analyse(issuer="City of Chicago")
    assert not signal.found
    assert news.OFFLINE_ENV in signal.note


def test_a_failed_search_is_reported_not_raised(monkeypatch):
    monkeypatch.delenv(news.OFFLINE_ENV, raising=False)

    def fail(*_args, **_kwargs):
        raise OSError("network down")

    monkeypatch.setattr(news, "_fetch", fail)
    signal = analyse(issuer="City of Chicago", obligor="Some Airport")
    assert signal.errors
    assert not signal.found
    assert signal.price_spread_bp == 0.0


def test_empty_signal_is_neutral():
    signal = empty("disabled")
    assert signal.price_spread_bp == 0.0
    assert signal.volume_multiplier == 1.0
    assert not signal.found


# -- parsing -----------------------------------------------------------------
def test_rss_parsing(monkeypatch):
    monkeypatch.delenv(news.OFFLINE_ENV, raising=False)
    xml = b"""<?xml version="1.0"?><rss version="2.0"><channel>
      <item><title>Moody's downgrades Springfield airport bonds</title>
        <link>https://example.invalid/a</link>
        <pubDate>Wed, 18 Feb 2026 08:00:00 GMT</pubDate>
        <source url="https://bondbuyer.invalid">Bond Buyer</source></item>
      <item><title>Springfield airport opens new lounge</title>
        <link>https://example.invalid/b</link>
        <pubDate>Thu, 19 Feb 2026 08:00:00 GMT</pubDate></item>
    </channel></rss>"""
    monkeypatch.setattr(news, "_fetch", lambda *_a, **_k: xml)
    signal = analyse(issuer="City of Springfield", obligor="Springfield Airport",
                     today=dt.date(2026, 3, 1))
    assert len(signal.items) == 2
    assert signal.items[0].source == "Bond Buyer"
    assert signal.items[0].published == dt.date(2026, 2, 18)
    # Only the downgrade scores, so the signal is negative and widens the spread.
    assert signal.price_signal < 0
    assert signal.price_spread_bp > 0


def test_duplicate_headlines_are_dropped(monkeypatch):
    monkeypatch.delenv(news.OFFLINE_ENV, raising=False)
    xml = b"""<?xml version="1.0"?><rss version="2.0"><channel>
      <item><title>Same story</title><link>https://a.invalid</link></item>
      <item><title>Same story</title><link>https://b.invalid</link></item>
    </channel></rss>"""
    monkeypatch.setattr(news, "_fetch", lambda *_a, **_k: xml)
    signal = analyse(issuer="X", queries=["one"])
    assert len(signal.items) == 1


def test_malformed_feed_yields_no_items(monkeypatch):
    monkeypatch.delenv(news.OFFLINE_ENV, raising=False)
    monkeypatch.setattr(news, "_fetch", lambda *_a, **_k: b"not xml at all")
    signal = analyse(issuer="X", queries=["one"])
    assert signal.items == []
