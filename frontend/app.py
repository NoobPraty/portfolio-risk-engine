from __future__ import annotations

import os
import httpx
import pandas as pd
import streamlit as st

DEFAULT_API_URL = os.getenv("API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")

st.set_page_config(page_title="Portfolio Risk Engine", layout="wide")
st.title("Portfolio Risk Engine")
st.caption("NSE / NIFTY 50 valuation, VaR, drawdown, and benchmark sensitivity")

api_url = st.sidebar.text_input("Backend API URL", value=DEFAULT_API_URL).rstrip("/")

try:
    health = httpx.get(f"{api_url}/health", timeout=5.0).json()
    st.sidebar.success(f"API: {health.get('status')} | DB: {health.get('database')}")
except Exception as exc:
    st.sidebar.error(f"API unreachable: {exc}")

tab_risk, tab_create, tab_ingest = st.tabs(["Risk Dashboard", "Create Portfolio", "Ingest Prices"])

with tab_ingest:
    st.subheader("Ingest NSE / Benchmark Prices")
    symbols_raw = st.text_input("Symbols (comma-separated)", value="^NSEI, RELIANCE.NS, TCS.NS")
    period = st.selectbox("Lookback Period", ["1mo", "3mo", "6mo", "1y", "2y"], index=3)
    if st.button("Run Ingestion", type="primary"):
        symbols = [s.strip().upper() for s in symbols_raw.split(",") if s.strip()]
        with st.spinner("Fetching and upserting OHLCV data..."):
            resp = httpx.post(
                f"{api_url}/ingest/prices",
                json={"symbols": symbols, "period": period, "interval": "1d", "auto_adjust": False},
                timeout=60.0,
            )
        if resp.is_success:
            st.dataframe(pd.DataFrame(resp.json()), use_container_width=True)
        else:
            st.error(f"{resp.status_code}: {resp.text}")

with tab_create:
    st.subheader("Create Portfolio")
    p_name = st.text_input("Portfolio Name", value="NIFTY Core Equity")
    symbol = st.text_input("Ticker Symbol", value="RELIANCE.NS")
    qty = st.number_input("Quantity", min_value=0.0001, value=10.0, step=1.0)
    avg_price = st.number_input("Avg Buy Price (INR)", min_value=0.01, value=1200.0, step=10.0)
    sector = st.text_input("Sector (optional)", value="Energy")
    if st.button("Create Portfolio", type="primary"):
        payload = {
            "name": p_name,
            "holdings": [
                {
                    "symbol": symbol.strip().upper(),
                    "quantity": qty,
                    "avg_buy_price": avg_price,
                    "sector": sector.strip() or None,
                }
            ],
        }
        resp = httpx.post(f"{api_url}/portfolios", json=payload, timeout=15.0)
        if resp.is_success:
            created = resp.json()
            st.success(f"Created portfolio #{created['id']} ({created['name']})")
        else:
            st.error(f"{resp.status_code}: {resp.text}")

with tab_risk:
    st.subheader("Portfolio Risk Report")
    col_a, col_b = st.columns([1, 1])
    portfolio_id = col_a.number_input("Portfolio ID", min_value=1, value=2, step=1)
    benchmark = col_b.text_input("Benchmark", value="^NSEI")

    if st.button("Compute Risk", type="primary"):
        resp = httpx.get(
            f"{api_url}/portfolios/{int(portfolio_id)}/risk",
            params={"benchmark": benchmark.strip()},
            timeout=20.0,
        )
        if not resp.is_success:
            st.error(f"{resp.status_code}: {resp.text}")
        else:
            data = resp.json()
            if data["observations"] < 60:
                st.warning(
                    f"Only {data['observations']} return observations available; annualized return/alpha "
                    "and tail VaR estimates will stabilize once you ingest 6mo-1y of history."
                )

            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Market Value (INR)", f"{float(data['total_market_value']):,.2f}")
            c2.metric("Annualized Volatility", f"{data['annualized_volatility'] * 100:.2f}%")
            c3.metric("Beta vs Benchmark", "N/A" if data["beta"] is None else f"{data['beta']:.2f}")
            c4.metric("Max Drawdown", f"{data['drawdown']['max_drawdown'] * 100:.2f}%")

            v1, v2, v3, v4 = st.columns(4)
            v1.metric("Hist VaR 95%", f"{data['hist_var_95'] * 100:.2f}%")
            v2.metric("Hist VaR 99%", f"{data['hist_var_99'] * 100:.2f}%")
            v3.metric("Param VaR 95% (no drift)", f"{data['param_var_95_no_drift'] * 100:.2f}%")
            v4.metric("Param VaR 95% (w/ drift)", f"{data['param_var_95_with_drift'] * 100:.2f}%")

            st.markdown("**Holdings**")
            st.dataframe(pd.DataFrame(data["positions"]), use_container_width=True)