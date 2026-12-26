from __future__ import annotations

from fastapi import FastAPI

from app.api.routes import router as api_router

app = FastAPI(
    title="Portfolio Risk Engine",
    version="0.1.0",
    description="NSE/NIFTY portfolio ingestion, valuation, VaR, drawdown, and benchmark risk API.",
)

app.include_router(api_router)