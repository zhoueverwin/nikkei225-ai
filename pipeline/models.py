"""
Pydantic data models for extracted financial data.

These models define the structured JSON that gets stored in the financial_data table
and fed into the report generation prompts.
"""

from __future__ import annotations
from pydantic import BaseModel, Field
from typing import Optional


class PeriodPair(BaseModel):
    """A financial metric with current and prior period values."""
    current: Optional[float] = None
    prior: Optional[float] = None
    yoy_pct: Optional[float] = None


class PLData(BaseModel):
    """Profit & Loss statement summary."""
    revenue: PeriodPair = Field(default_factory=PeriodPair)
    operating_profit: PeriodPair = Field(default_factory=PeriodPair)
    ordinary_profit: PeriodPair = Field(default_factory=PeriodPair)     # JP-GAAP
    pretax_profit: PeriodPair = Field(default_factory=PeriodPair)       # IFRS
    net_income: PeriodPair = Field(default_factory=PeriodPair)
    comprehensive_income: PeriodPair = Field(default_factory=PeriodPair)


class BSData(BaseModel):
    """Balance sheet summary."""
    total_assets: PeriodPair = Field(default_factory=PeriodPair)
    net_assets: PeriodPair = Field(default_factory=PeriodPair)
    equity: PeriodPair = Field(default_factory=PeriodPair)
    equity_ratio: PeriodPair = Field(default_factory=PeriodPair)
    bps: PeriodPair = Field(default_factory=PeriodPair)


class CFData(BaseModel):
    """Cash flow statement summary."""
    operating: Optional[float] = None
    investing: Optional[float] = None
    financing: Optional[float] = None
    ending_cash: Optional[float] = None


class PerShareData(BaseModel):
    """Per-share metrics."""
    eps: PeriodPair = Field(default_factory=PeriodPair)
    diluted_eps: PeriodPair = Field(default_factory=PeriodPair)
    bps: PeriodPair = Field(default_factory=PeriodPair)
    dps_interim: Optional[float] = None
    dps_annual: Optional[float] = None
    dps_annual_prior: Optional[float] = None
    dps_annual_forecast: Optional[float] = None


class ForecastData(BaseModel):
    """Full-year company guidance (会社予想)."""
    revenue: Optional[float] = None
    revenue_yoy_pct: Optional[float] = None
    operating_profit: Optional[float] = None
    operating_profit_yoy_pct: Optional[float] = None
    net_income: Optional[float] = None
    net_income_yoy_pct: Optional[float] = None
    eps_forecast: Optional[float] = None
    dps_forecast: Optional[float] = None
    revision_flag: bool = False
    revision_direction: Optional[str] = None  # "up" | "down" | None


class Segment(BaseModel):
    """Business segment breakdown."""
    name: str
    revenue: Optional[float] = None
    profit: Optional[float] = None
    prior_revenue: Optional[float] = None
    prior_profit: Optional[float] = None
    yoy_pct: Optional[float] = None


class FinancialData(BaseModel):
    """
    Complete extracted financial data from a single 決算短信.

    This is stored as JSON in the financial_data table and
    used as input for report generation prompts.
    """
    company_code: str
    company_name: str = ""
    fiscal_year: str                  # "2026年3月期"
    fiscal_period: str                # "Q1" | "Q2" | "Q3" | "full_year"
    accounting_standard: str = ""     # "IFRS" | "JP-GAAP" | "US-GAAP"
    unit: int = 1_000_000             # 百万円
    currency: str = "JPY"

    pl: PLData = Field(default_factory=PLData)
    bs: BSData = Field(default_factory=BSData)
    cf: CFData = Field(default_factory=CFData)
    per_share: PerShareData = Field(default_factory=PerShareData)
    forecasts: ForecastData = Field(default_factory=ForecastData)
    segments: list[Segment] = Field(default_factory=list)

    extraction_method: str = ""       # "regex" | "claude" | "hybrid"
    confidence: float = 0.0
