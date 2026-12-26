from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class HealthResponse(BaseModel):
    status: str
    database: str


class IngestRequest(BaseModel):
    symbols: list[str] = Field(min_length=1, examples=[["^NSEI", "RELIANCE.NS"]])
    period: str = Field(default="1y", examples=["1mo", "6mo", "1y", "2y"])
    interval: str = Field(default="1d")
    auto_adjust: bool = False


class IngestionSummaryOut(BaseModel):
    symbol: str
    rows_received: int
    rows_upserted: int
    min_date: date | None
    max_date: date | None


class HoldingCreate(BaseModel):
    symbol: str
    quantity: Decimal = Field(gt=0)
    avg_buy_price: Decimal = Field(gt=0)
    name: str | None = None
    sector: str | None = None


class PortfolioCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    holdings: list[HoldingCreate] = Field(min_length=1)


class PortfolioOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    created_at: datetime


class PositionSnapshotOut(BaseModel):
    symbol: str
    name: str
    is_benchmark: bool
    quantity: Decimal
    latest_price: Decimal
    market_value: Decimal
    weight: float


class DrawdownStatsOut(BaseModel):
    max_drawdown: float
    peak_date: date | None
    trough_date: date | None


class RiskReportOut(BaseModel):
    portfolio_id: int
    portfolio_name: str
    benchmark_symbol: str
    as_of_date: date | None
    observations: int
    total_market_value: Decimal
    annualized_return: float
    annualized_volatility: float
    beta: float | None
    annualized_alpha: float | None
    hist_var_95: float
    hist_var_99: float
    param_var_95_no_drift: float
    param_var_99_no_drift: float
    param_var_95_with_drift: float
    param_var_99_with_drift: float
    drawdown: DrawdownStatsOut
    positions: list[PositionSnapshotOut]