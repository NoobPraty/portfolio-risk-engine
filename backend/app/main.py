from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import app.models.tables  # noqa: F401
from app.api.routes import router as api_router
from app.core.database import Base, engine


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
title="Portfolio Risk Engine",
version="0.1.0",
description="NSE/NIFTY portfolio ingestion, valuation, VaR, drawdown, and benchmark risk API.",
lifespan=lifespan,
)

allowed_origins = [
o.strip()
for o in os.getenv("CORS_ORIGINS", "*").split(",")
if o.strip()
]

app.add_middleware(
CORSMiddleware,
allow_origins=allowed_origins or ["*"],
allow_credentials=True,
allow_methods=["*"],
allow_headers=["*"],
)

app.include_router(api_router)
