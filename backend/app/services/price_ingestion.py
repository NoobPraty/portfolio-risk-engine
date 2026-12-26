from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Iterable

import pandas as pd
import yfinance as yf
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models.tables import Asset, DailyPrice


@dataclass(slots=True)
class IngestionSummary:
    symbol: str
    rows_received: int
    rows_upserted: int
    min_date: date | None
    max_date: date | None


def _to_decimal(value: object, scale: str = "0.0001") -> Decimal:
    if value is None or (isinstance(value, float) and pd.isna(value)) or pd.isna(value):
        raise ValueError(f"Missing numeric value: {value!r}")
    try:
        dec = Decimal(str(value).strip())
    except InvalidOperation as exc:
        raise ValueError(f"Invalid decimal value: {value!r}") from exc
    return dec.quantize(Decimal(scale))


def _normalize_date(value: object) -> date:
    ts = pd.Timestamp(value)
    if ts.tzinfo is not None:
        ts = ts.tz_convert("Asia/Kolkata")
    return ts.date()


def get_or_create_asset(
    db: Session,
    *,
    symbol: str,
    name: str | None = None,
    sector: str | None = None,
    exchange: str = "NSE",
    is_benchmark: bool | None = None,
) -> Asset:
    normalized_symbol = symbol.strip().upper()
    stmt = select(Asset).where(Asset.symbol == normalized_symbol)
    asset = db.execute(stmt).scalar_one_or_none()

    benchmark_flag = is_benchmark if is_benchmark is not None else (normalized_symbol == "^NSEI")

    if asset is None:
        asset = Asset(
            symbol=normalized_symbol,
            name=(name or normalized_symbol).strip(),
            sector=sector,
            exchange="INDEX" if normalized_symbol == "^NSEI" else exchange,
            is_benchmark=benchmark_flag,
        )
        db.add(asset)
        db.flush()
    else:
        if name and asset.name == asset.symbol:
            asset.name = name.strip()
        if sector and asset.sector is None:
            asset.sector = sector
        if benchmark_flag and not asset.is_benchmark:
            asset.is_benchmark = True
    return asset


def _flatten_ohlcv_columns(df: pd.DataFrame, symbol: str) -> pd.DataFrame:
    if isinstance(df.columns, pd.MultiIndex):
        # yfinance >= 0.2.40 often returns (Price, Ticker) MultiIndex
        if symbol in df.columns.get_level_values(-1):
            df = df.xs(symbol, axis=1, level=-1)
        elif symbol in df.columns.get_level_values(0):
            df = df.xs(symbol, axis=1, level=0)
        else:
            df = df.copy()
            df.columns = [col[0] for col in df.columns]
    return df


def upsert_prices_from_dataframe(
    db: Session,
    *,
    symbol: str,
    df: pd.DataFrame,
    name: str | None = None,
    sector: str | None = None,
    exchange: str = "NSE",
    is_benchmark: bool | None = None,
    chunk_size: int = 500,
) -> IngestionSummary:
    if df.empty:
        return IngestionSummary(symbol=symbol.upper(), rows_received=0, rows_upserted=0, min_date=None, max_date=None)

    frame = _flatten_ohlcv_columns(df, symbol).copy()
    frame.columns = [str(c).strip().lower().replace(" ", "_") for c in frame.columns]

    if "trade_date" not in frame.columns:
        if "date" in frame.columns:
            frame["trade_date"] = frame["date"]
        elif isinstance(frame.index, pd.DatetimeIndex) or frame.index.name in {"Date", "Datetime", "trade_date"}:
            frame = frame.reset_index()
            first_col = frame.columns[0]
            frame = frame.rename(columns={first_col: "trade_date"})
        else:
            raise ValueError("DataFrame must include a 'trade_date'/'date' column or DatetimeIndex.")

    if "adj_close" not in frame.columns:
        frame["adj_close"] = frame["close"]

    required_cols = {"trade_date", "open", "high", "low", "close", "adj_close", "volume"}
    missing = required_cols - set(frame.columns)
    if missing:
        raise ValueError(f"Missing required OHLCV columns for {symbol}: {sorted(missing)}")

    asset = get_or_create_asset(
        db,
        symbol=symbol,
        name=name,
        sector=sector,
        exchange=exchange,
        is_benchmark=is_benchmark,
    )

    # Deduplicate within the incoming batch so PostgreSQL ON CONFLICT never hits
    # "ON CONFLICT DO UPDATE command cannot affect row a second time".
    deduped_rows: dict[date, dict[str, object]] = {}
    for row in frame.to_dict(orient="records"):
        if pd.isna(row["close"]) or pd.isna(row["open"]):
            continue
        trade_dt = _normalize_date(row["trade_date"])
        deduped_rows[trade_dt] = {
            "asset_id": asset.id,
            "trade_date": trade_dt,
            "open": _to_decimal(row["open"]),
            "high": _to_decimal(row["high"]),
            "low": _to_decimal(row["low"]),
            "close": _to_decimal(row["close"]),
            "adj_close": _to_decimal(row["adj_close"]),
            "volume": int(float(row["volume"])) if not pd.isna(row["volume"]) else 0,
        }

    records = list(deduped_rows.values())
    total_upserted = 0

    for i in range(0, len(records), chunk_size):
        batch = records[i : i + chunk_size]
        stmt = insert(DailyPrice).values(batch)
        stmt = stmt.on_conflict_do_update(
            index_elements=[DailyPrice.asset_id, DailyPrice.trade_date],
            set_={
                "open": stmt.excluded.open,
                "high": stmt.excluded.high,
                "low": stmt.excluded.low,
                "close": stmt.excluded.close,
                "adj_close": stmt.excluded.adj_close,
                "volume": stmt.excluded.volume,
            },
        )
        db.execute(stmt)
        total_upserted += len(batch)

    db.commit()

    dates = [r["trade_date"] for r in records if isinstance(r["trade_date"], date)]
    return IngestionSummary(
        symbol=asset.symbol,
        rows_received=len(frame),
        rows_upserted=total_upserted,
        min_date=min(dates) if dates else None,
        max_date=max(dates) if dates else None,
    )


def ingest_prices_from_csv(
    db: Session,
    *,
    symbol: str,
    csv_path: str | Path,
    name: str | None = None,
    sector: str | None = None,
    exchange: str = "NSE",
    is_benchmark: bool | None = None,
) -> IngestionSummary:
    df = pd.read_csv(Path(csv_path))
    return upsert_prices_from_dataframe(
        db,
        symbol=symbol,
        df=df,
        name=name,
        sector=sector,
        exchange=exchange,
        is_benchmark=is_benchmark,
    )


def ingest_nse_prices(
    db: Session,
    *,
    symbols: Iterable[str],
    period: str = "1y",
    interval: str = "1d",
    auto_adjust: bool = False,
) -> list[IngestionSummary]:
    summaries: list[IngestionSummary] = []
    for raw_symbol in symbols:
        symbol = raw_symbol.strip().upper()
        df = yf.download(
            tickers=symbol,
            period=period,
            interval=interval,
            auto_adjust=auto_adjust,
            progress=False,
            threads=False,
        )
        summary = upsert_prices_from_dataframe(db, symbol=symbol, df=df)
        summaries.append(summary)
    return summaries