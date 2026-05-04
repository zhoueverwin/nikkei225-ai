"""
Pydantic models — SINGLE SOURCE OF TRUTH for the entire agent system.

All modules import types from here. Never redefine these elsewhere.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class DocType(str, Enum):
    KESSAN_TANSHIN = "kessan_tanshin"
    YUHO = "yuho"
    CHUKI_KEIKAKU = "chuki_keikaku"
    NEWS = "news"
    IR_PRESENTATION = "ir_presentation"


# ---------------------------------------------------------------------------
# Financial data models
# ---------------------------------------------------------------------------

class PeriodMetrics(BaseModel):
    fiscal_period: str
    revenue: Decimal
    operating_profit: Decimal
    ordinary_profit: Decimal
    net_income: Decimal
    eps: Decimal
    dividend_per_share: Decimal | None = None
    extra: dict[str, Any] = {}


class CompanyGuidance(BaseModel):
    fiscal_year: str
    revenue_forecast: Decimal
    operating_profit_forecast: Decimal
    net_income_forecast: Decimal


class CalculatedMetric(BaseModel):
    name: str
    value: float
    unit: str  # "percent", "yen", "ratio"
    interpretation: str = ""


# ---------------------------------------------------------------------------
# Financial Analyzer (Rapid Rating Stage 1)
# ---------------------------------------------------------------------------

class FinancialAnalyzerInput(BaseModel):
    company_ticker: str
    company_name: str
    current_period: PeriodMetrics
    previous_quarter: PeriodMetrics | None = None
    same_quarter_last_year: PeriodMetrics | None = None
    company_guidance: CompanyGuidance | None = None


class FinancialAnalyzerOutput(BaseModel):
    company_ticker: str
    fiscal_period: str
    metrics: dict[str, CalculatedMetric] = {}
    flags: list[str] = []
    raw_analysis: str = ""


# ---------------------------------------------------------------------------
# Business Analyzer (Rapid Rating Stage 2)
# ---------------------------------------------------------------------------

class ReportSection(BaseModel):
    title: str
    content: str
    section_type: str  # "earnings_overview", "segment_analysis", "outlook", etc.


class BusinessAnalyzerInput(BaseModel):
    financial_output: FinancialAnalyzerOutput
    qualitative_text: str = ""
    recent_news: list[str] = []


class WeightedFactor(BaseModel):
    factor: str
    weight: float = 1.0
    evidence: str = ""


class BusinessAnalyzerOutput(BaseModel):
    company_ticker: str
    fiscal_period: str
    sections: list[ReportSection] = []
    # Factors now carry inline weight+evidence at the source stage so the
    # Conclusion Deriver trusts them instead of re-weighting blindly.
    positive_factors: list[WeightedFactor] = []
    negative_factors: list[WeightedFactor] = []
    raw_analysis: str = ""


# ---------------------------------------------------------------------------
# Conclusion Deriver (Rapid Rating Stage 3)
# ---------------------------------------------------------------------------

class ConclusionInput(BaseModel):
    business_output: BusinessAnalyzerOutput


# 5-way rating replaces the old POSITIVE/NEGATIVE binary. Mapping from
# net_score = Σ(positive weights) − Σ(negative weights):
#   >  0.40  → POSITIVE
#   0.10–0.40 → SLIGHTLY_POSITIVE
#   −0.10 – 0.10 → MIXED
#   −0.40 – −0.10 → SLIGHTLY_NEGATIVE
#   < −0.40  → NEGATIVE
# Critical negatives (不正・規制措置・継続企業の疑義) force NEGATIVE regardless.
Rating = Literal[
    "POSITIVE",
    "SLIGHTLY_POSITIVE",
    "MIXED",
    "SLIGHTLY_NEGATIVE",
    "NEGATIVE",
]


class ConclusionOutput(BaseModel):
    company_ticker: str
    fiscal_period: str
    rating: Rating
    rating_explanation: str = ""
    positive_factors: list[WeightedFactor] = []
    negative_factors: list[WeightedFactor] = []
    confidence: float = 0.5


# ---------------------------------------------------------------------------
# Memo / Graph memory
# ---------------------------------------------------------------------------

class MemoContent(BaseModel):
    executive_summary: str
    key_findings: list[str] = []
    themes: list[str] = []
    open_questions: list[str] = []
    raw_text: str = ""


class MemoNode(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    memo_type: str  # "rapid_rating", "deep_research", "quarterly_analysis"
    company_ticker: str | None = None
    fiscal_period: str | None = None
    content: MemoContent
    generated_at: datetime = Field(default_factory=datetime.utcnow)
    agent_id: str = ""
    parent_memo_id: str | None = None


# ---------------------------------------------------------------------------
# Deep Research (AutoFAS)
# ---------------------------------------------------------------------------

class AnalysisTask(BaseModel):
    task_id: str = Field(default_factory=lambda: str(uuid4()))
    description: str
    target_company: str | None = None
    required_doc_types: list[DocType] = []
    focus_areas: list[str] = []


class AnalysisUnitOutput(BaseModel):
    task_id: str
    findings: str = ""
    referenced_doc_ids: list[str] = []
    themes_identified: list[str] = []
    confidence: float = 0.5


class MacroAgentState(BaseModel):
    query: ResearchQuery | None = None
    iteration: int = 0
    accumulated_findings: list[AnalysisUnitOutput] = []
    identified_themes: list[str] = []
    coverage_assessment: str = ""
    status: Literal["thinking", "assigning", "checking", "complete"] = "thinking"


class ResearchQuery(BaseModel):
    query_text: str
    target_companies: list[str] = []
    target_sectors: list[str] = []
    depth: Literal["standard", "deep"] = "standard"


class ResearchReport(BaseModel):
    query: ResearchQuery
    title: str = ""
    executive_summary: str = ""
    sections: list[ReportSection] = []
    memos_used: list[str] = []
    generated_at: datetime = Field(default_factory=datetime.utcnow)


# ---------------------------------------------------------------------------
# LLM client types
# ---------------------------------------------------------------------------

class LLMCallConfig(BaseModel):
    model: str = "claude-sonnet-4-20250514"
    max_input_tokens: int = 100_000
    max_output_tokens: int = 8_192
    temperature: float = 0.3
    timeout_seconds: int = 600


class LLMResponse(BaseModel):
    content: str
    input_tokens: int = 0
    output_tokens: int = 0
    model: str = ""
    latency_ms: int = 0


# Fix forward reference for MacroAgentState.query
MacroAgentState.model_rebuild()
