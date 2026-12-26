from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.tables import Asset, DailyPrice, Portfolio, PortfolioHolding


@dataclass(slots=True)
class PositionSnapshot:
    symbol: str
    name: str
    is_benchmark: bool
    quantity: Decimal
    latest_price: Decimal
    market_value: Decimal
    weight: float


@dataclass(slots=True)
class DrawdownStats:
    max_drawdown: float
    peak_date: date | None
    trough_date: date | None


@dataclass(slots=True)
class RiskReport:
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
    drawdown: DrawdownStats
    positions: list[PositionSnapshot]


def _normal_z(confidence: float) -> float:
    if confidence == 0.95:
        return 1.6448536269514722
    if confidence == 0.99:
        return 2.3263478740408408
    raise ValueError(f"Unsupported confidence level: {confidence}")


def compute_drawdown(returns: pd.Series) -> DrawdownStats:
    if returns.empty:
        return DrawdownStats(max_drawdown=0.0, peak_date=None, trough_date=None)

    wealth = (1.0 + returns).cumprod()
    running_peak = wealth.cummax()
    drawdown = (wealth / running_peak) - 1.0

    trough_idx = drawdown.idxmin()
    max_dd = float(drawdown.loc[trough_idx])

    peak_slice = wealth.loc[:trough_idx]
    peak_idx = peak_slice.idxmax() if not peak_slice.empty else None

    return DrawdownStats(
        max_drawdown=max_dd,
        peak_date=peak_idx if isinstance(peak_idx, date) else None,
        trough_date=trough_idx if isinstance(trough_idx, date) else None,
    )


def compute_portfolio_risk(
    db: Session,
    *,
    portfolio_id: int,
    benchmark_symbol: str = "^NSEI",
    trading_days: int = 252,
) -> RiskReport:
    portfolio = db.get(Portfolio, portfolio_id)
    if portfolio is None:
        raise ValueError(f"Portfolio {portfolio_id} not found.")

    holdings_rows = db.execute(
        select(PortfolioHolding, Asset)
        .join(Asset, PortfolioHolding.asset_id == Asset.id)
        .where(PortfolioHolding.portfolio_id == portfolio_id)
    ).all()

    if not holdings_rows:
        raise ValueError(f"Portfolio {portfolio_id} has no holdings.")

    asset_ids = [asset.id for _, asset in holdings_rows]

    bench_asset = db.execute(
        select(Asset).where(Asset.symbol == benchmark_symbol.strip().upper())
    ).scalar_one_or_none()

    query_ids = list(dict.fromkeys(asset_ids + ([bench_asset.id] if bench_asset else [])))

    price_rows = db.execute(
        select(DailyPrice.asset_id, DailyPrice.trade_date, DailyPrice.adj_close)
        .where(DailyPrice.asset_id.in_(query_ids))
        .order_by(DailyPrice.trade_date.asc())
    ).all()

    if not price_rows:
        raise ValueError("No daily_prices found for portfolio assets.")

    prices_df = pd.DataFrame(
        [
            {"asset_id": r.asset_id, "trade_date": r.trade_date, "adj_close": float(r.adj_close)}
            for r in price_rows
        ]
    )
    wide_prices = prices_df.pivot(index="trade_date", columns="asset_id", values="adj_close").sort_index()

    # Latest prices & weights
    snapshots: list[PositionSnapshot] = []
    raw_values: dict[int, Decimal] = {}
    total_val = Decimal("0")

    for holding, asset in holdings_rows:
        series = wide_prices[asset.id].dropna() if asset.id in wide_prices.columns else pd.Series(dtype=float)
        if series.empty:
            raise ValueError(f"Missing price history for asset {asset.symbol}.")
        latest_px = Decimal(str(series.iloc[-1]))
        mkt_val = holding.quantity * latest_px
        raw_values[asset.id] = mkt_val
        total_val += mkt_val

    if total_val <= 0:
        raise ValueError("Total portfolio market value must be positive.")

    weights: dict[int, float] = {}
    for holding, asset in holdings_rows:
        mkt_val = raw_values[asset.id]
        weight = float(mkt_val / total_val)
        weights[asset.id] = weight
        latest_px = Decimal(str(wide_prices[asset.id].dropna().iloc[-1]))
        snapshots.append(
            PositionSnapshot(
                symbol=asset.symbol,
                name=asset.name,
                is_benchmark=asset.is_benchmark,
                quantity=holding.quantity,
                latest_price=latest_px,
                market_value=mkt_val,
                weight=weight,
            )
        )

    asset_returns = wide_prices[asset_ids].pct_change().dropna(how="all")
    weight_vec = np.array([weights[aid] for aid in asset_ids], dtype=float)
    aligned_assets = asset_returns.dropna(axis=0, how="any")
    port_returns = pd.Series(
        aligned_assets.to_numpy(dtype=float) @ weight_vec,
        index=aligned_assets.index,
        name="portfolio_return",
    )

    if port_returns.empty:
        raise ValueError("Not enough overlapping return observations to compute risk.")

    mean_d = float(port_returns.mean())
    std_d = float(port_returns.std(ddof=1)) if len(port_returns) > 1 else 0.0

    ann_return = mean_d * trading_days
    ann_vol = std_d * np.sqrt(trading_days)

    # Benchmark beta & Jensen's alpha (annualized)
    beta: float | None = None
    ann_alpha: float | None = None
    if bench_asset is not None and bench_asset.id in wide_prices.columns:
        bench_ret = wide_prices[bench_asset.id].pct_change().dropna()
        joined = pd.DataFrame({"p": port_returns, "b": bench_ret}).dropna()
        if len(joined) > 1:
            cov_matrix = np.cov(joined["p"].to_numpy(dtype=float), joined["b"].to_numpy(dtype=float), ddof=1)
            bench_var = float(cov_matrix[1, 1])
            if bench_var > 0:
                beta = float(cov_matrix[0, 1] / bench_var)
                ann_alpha = float((joined["p"].mean() - beta * joined["b"].mean()) * trading_days)

    # VaR (expressed as positive loss magnitudes in return units, matching standard risk reporting)
    hist_var_95 = float(-np.percentile(port_returns.to_numpy(dtype=float), 5))
    hist_var_99 = float(-np.percentile(port_returns.to_numpy(dtype=float), 1))

    z95 = _normal_z(0.95)
    z99 = _normal_z(0.99)

    param_var_95_no_drift = z95 * std_d
    param_var_99_no_drift = z99 * std_d
    param_var_95_with_drift = -(mean_d - z95 * std_d)
    param_var_99_with_drift = -(mean_d - z99 * std_d)

    dd_stats = compute_drawdown(port_returns)
    as_of = port_returns.index[-1]

    return RiskReport(
        portfolio_id=portfolio.id,
        portfolio_name=portfolio.name,
        benchmark_symbol=benchmark_symbol.strip().upper(),
        as_of_date=as_of if isinstance(as_of, date) else None,
        observations=len(port_returns),
        total_market_value=total_val,
        annualized_return=ann_return,
        annualized_volatility=ann_vol,
        beta=beta,
        annualized_alpha=ann_alpha,
        hist_var_95=hist_var_95,
        hist_var_99=hist_var_99,
        param_var_95_no_drift=param_var_95_no_drift,
        param_var_99_no_drift=param_var_99_no_drift,
        param_var_95_with_drift=param_var_95_with_drift,
        param_var_99_with_drift=param_var_99_with_drift,
        drawdown=dd_stats,
        positions=snapshots,
    )