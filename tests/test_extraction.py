"""
Tests for the deterministic PDF extraction pipeline.

Validates parse_kessan_tanshin against two real 決算短信 PDFs:
- 9984 SoftBank Group (IFRS, Q2)
- 8058 Mitsubishi Corp (IFRS, Q2)
"""

import sys
from pathlib import Path

import pytest

# Allow imports from the project root
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline.kessan_parser import parse_kessan_tanshin

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

PDF_DIR = Path(__file__).resolve().parent.parent

PDF_9984 = PDF_DIR / "9984_2025-11-11_2026年３月期 第２四半期（中間期）決算短信〔ＩＦＲＳ〕（連結）.pdf"
PDF_8058 = PDF_DIR / "8058_2025-11-04_2026年3月期 第2四半期（中間期）決算短信〔ＩＦＲＳ〕(連結).pdf"


@pytest.fixture(scope="module")
def data_9984():
    return parse_kessan_tanshin(PDF_9984)


@pytest.fixture(scope="module")
def data_8058():
    return parse_kessan_tanshin(PDF_8058)


# ---------------------------------------------------------------------------
# 9984 SoftBank Group
# ---------------------------------------------------------------------------

class TestSoftBank9984:

    def test_9984_metadata(self, data_9984):
        assert data_9984.company_code == "9984"
        assert data_9984.accounting_standard == "IFRS"
        assert data_9984.fiscal_period == "Q2"

    def test_9984_pl(self, data_9984):
        rev = data_9984.pl.revenue
        assert rev.current == 3736843
        assert rev.yoy_pct == 7.7
        assert rev.prior == 3469922

        ptp = data_9984.pl.pretax_profit
        assert ptp.current == 3686382
        assert ptp.yoy_pct == 152.3

        ni = data_9984.pl.net_income
        assert ni.current == 2924066
        assert ni.yoy_pct == 190.9
        assert ni.prior == 1005319

    def test_9984_eps(self, data_9984):
        eps = data_9984.per_share.eps
        assert eps.current == 2041.5
        assert eps.prior == 680.7

        diluted = data_9984.per_share.diluted_eps
        assert diluted.current == 2039.55

    def test_9984_bs(self, data_9984):
        assert data_9984.bs.total_assets.current == 49161034

        er = data_9984.bs.equity_ratio
        assert er.current == 29.1
        assert er.prior == 25.7


# ---------------------------------------------------------------------------
# 8058 Mitsubishi Corp
# ---------------------------------------------------------------------------

class TestMitsubishi8058:

    def test_8058_metadata(self, data_8058):
        assert data_8058.company_code == "8058"
        assert data_8058.accounting_standard == "IFRS"
        assert data_8058.fiscal_period == "Q2"

    def test_8058_pl(self, data_8058):
        rev = data_8058.pl.revenue
        assert rev.current == 8637843
        assert rev.yoy_pct == -7.7
        assert rev.prior == 9354751

        ptp = data_8058.pl.pretax_profit
        assert ptp.current == 458472
        assert ptp.yoy_pct == -49.3

        ni = data_8058.pl.net_income
        assert ni.current == 355796
        assert ni.yoy_pct == -42.4
        assert ni.prior == 618055

    def test_8058_eps(self, data_8058):
        eps = data_8058.per_share.eps
        assert eps.current == 91.87
        assert eps.prior == 152.73

    def test_8058_bs(self, data_8058):
        er = data_8058.bs.equity_ratio
        assert er.current == 41.4
        assert er.prior == 43.6


# ---------------------------------------------------------------------------
# Confidence
# ---------------------------------------------------------------------------

class TestConfidence:

    def test_confidence_9984(self, data_9984):
        assert data_9984.confidence == 1.0

    def test_confidence_8058(self, data_8058):
        assert data_8058.confidence == 1.0
