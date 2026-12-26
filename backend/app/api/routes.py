from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.models.tables import Portfolio, PortfolioHolding
from app.schemas.risk import (
    HealthResponse,
    IngestRequest,
    IngestionSummaryOut,
    PortfolioCreate,
    PortfolioOut,
    RiskReportOut,
)
from app.services.price_ingestion import get_or_create_asset, ingest_nse_prices
from app.services.risk_engine import compute_portfolio_risk

router = APIRouter()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@router.get("/health", response_model=HealthResponse)
def health_check(db: Session = Depends(get_db)) -> HealthResponse:
    db.execute(text("SELECT 1"))
    return HealthResponse(status="ok", database="connected")


@router.post("/ingest/prices", response_model=list[IngestionSummaryOut])
def ingest_prices(payload: IngestRequest, db: Session = Depends(get_db)):
    summaries = ingest_nse_prices(
        db,
        symbols=payload.symbols,
        period=payload.period,
        interval=payload.interval,
        auto_adjust=payload.auto_adjust,
    )
    return [
        IngestionSummaryOut(
            symbol=s.symbol,
            rows_received=s.rows_received,
            rows_upserted=s.rows_upserted,
            min_date=s.min_date,
            max_date=s.max_date,
        )
        for s in summaries
    ]


@router.post("/portfolios", response_model=PortfolioOut, status_code=201)
def create_portfolio(payload: PortfolioCreate, db: Session = Depends(get_db)) -> Portfolio:
    portfolio = Portfolio(name=payload.name.strip())
    db.add(portfolio)
    db.flush()

    for item in payload.holdings:
        asset = get_or_create_asset(
            db,
            symbol=item.symbol,
            name=item.name,
            sector=item.sector,
        )
        db.add(
            PortfolioHolding(
                portfolio_id=portfolio.id,
                asset_id=asset.id,
                quantity=item.quantity,
                avg_buy_price=item.avg_buy_price,
            )
        )

    db.commit()
    db.refresh(portfolio)
    return portfolio


@router.get("/portfolios/{portfolio_id}/risk", response_model=RiskReportOut)
def get_portfolio_risk(
    portfolio_id: int,
    benchmark: str = Query(default="^NSEI"),
    db: Session = Depends(get_db),
):
    try:
        report = compute_portfolio_risk(db, portfolio_id=portfolio_id, benchmark_symbol=benchmark)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return report