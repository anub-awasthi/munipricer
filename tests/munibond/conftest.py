import os

import pytest

# The suite must never depend on a live news search: it would be slow, flaky
# and different on every run. Tests that exercise the news code do so against
# fixed headlines instead.
os.environ.setdefault("MUNIBOND_NO_NETWORK", "1")

from munibond.maturities import enrich, parse_maturities
from munibond.pdf import load_text

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")
REAL_OS_CACHE = os.path.join(os.path.dirname(__file__), "..", "..", ".cache", "ohare.pages.txt")


@pytest.fixture(scope="session")
def sample_text() -> str:
    with open(os.path.join(FIXTURES, "sample_cover.txt"), encoding="utf-8") as fh:
        return fh.read()


@pytest.fixture(scope="session")
def sample_doc(sample_text):
    return load_text("sample_cover.txt", sample_text)


@pytest.fixture(scope="session")
def sample_maturities(sample_doc):
    import datetime as dt

    maturities, meta = parse_maturities(sample_doc)
    enrich(maturities, dt.date(2018, 12, 12), 2029)
    return maturities, meta


@pytest.fixture(scope="session")
def ohare_doc():
    """The real O'Hare statement, when a cached text extraction is present.

    Tests that depend on it skip rather than fail, so the suite runs in a clean
    checkout where the 5 MB PDF is not available.
    """
    if not os.path.exists(REAL_OS_CACHE):
        pytest.skip("no cached O'Hare text extraction (.cache/ohare.pages.txt)")
    with open(REAL_OS_CACHE, encoding="utf-8", errors="replace") as fh:
        return load_text("ES1223210-ES954659-ES1356129.pdf", fh.read())
