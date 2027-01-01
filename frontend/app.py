from __future__ import annotations

import os
import httpx
import pandas as pd
import streamlit as st

DEFAULT_API_URL = os.getenv("API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")

st.set_page_config(page_title="Portfolio Risk Engine", layout="wide")
st.markdown(
    """
    <style>
        /* Editorial spacing & calm width */
        .block-container {
            max-width: 1120px;
            padding-top: 1.8rem;
            padding-bottom: 3rem;
        }
        /* Keep every INR value, beta, and VaR aligned vertically */
        [data-testid="stMetricValue"] {
            font-variant-numeric: tabular-nums;
            letter-spacing: -0.02em;
            font-weight: 600;
        }
        [data-testid="stMetricLabel"] {
            font-size: 0.78rem;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: rgba(237, 234, 228, 0.58);
        }
        /* Quiet hairline rule instead of boxed cards */
        .desk-rule {
            border: 0;
            border-top: 1px solid rgba(237, 234, 228, 0.14);
            margin: 1rem 0 1.4rem 0;
        }
        .desk-kicker {
            font-size: 0.75rem;
            text-transform: uppercase;
            letter-spacing: 0.1em;
            color: #C2410C;
            margin-bottom: 0.2rem;
            font-weight: 600;
        }
        .desk-title {
            font-size: 2.05rem;
            font-weight: 600;
            letter-spacing: -0.025em;
            margin: 0 0 0.25rem 0;
            color: #EDEAE4;
        }
        .desk-sub {
            color: rgba(237, 234, 228, 0.68);
            font-size: 0.95rem;
            margin-bottom: 0.6rem;
        }
        .desk-note {
            color: rgba(237, 234, 228, 0.76);
            font-size: 0.92rem;
            line-height: 1.55;
            border-left: 2px solid #C2410C;
            padding: 0.25rem 0 0.25rem 0.9rem;
            margin: 1rem 0 1.1rem 0;
        }
        .status-line {
            font-size: 0.82rem;
            color: rgba(237, 234, 228, 0.65);
            font-variant-numeric: tabular-nums;
        }
        .status-dot-ok { color: #22C55E; }
        .status-dot-err { color: #EF4444; }
    </style>
    """,
    unsafe_allow_html=True,
)

st.markdown('<div class="desk-kicker">NSE · NIFTY 50 Risk Desk</div>', unsafe_allow_html=True)
st.markdown('<div class="desk-title">Portfolio Risk Engine</div>', unsafe_allow_html=True)
st.markdown(
    '<div class="desk-sub">Market valuation, benchmark beta, drawdown, and tail-risk diagnostics.</div>',
    unsafe_allow_html=True,
)
st.markdown('<hr class="desk-rule">', unsafe_allow_html=True)

# Sidebar: quiet status + collapsed connection settings
if "api_url" not in st.session_state:
    st.session_state["api_url"] = DEFAULT_API_URL

with st.sidebar:
    current_api_url = st.session_state["api_url"].rstrip("/")
    try:
        health = httpx.get(f"{current_api_url}/health", timeout=5.0).json()
        st.markdown(
            f'<div class="status-line"><span class="status-dot-ok">●</span> '
            f'API: {health.get("status")} · DB: {health.get("database")}</div>',
            unsafe_allow_html=True,
        )
    except Exception as exc:
        st.markdown(
            '<div class="status-line"><span class="status-dot-err">●</span> API unreachable</div>',
            unsafe_allow_html=True,
        )
        st.caption(str(exc))

    st.markdown('<hr class="desk-rule">', unsafe_allow_html=True)
    with st.expander("Connection settings", expanded=False):
        edited_url = st.text_input("Backend API URL", value=current_api_url)
        st.session_state["api_url"] = edited_url.strip().rstrip("/")

api_url = st.session_state["api_url"]

tab_risk, tab_create, tab_ingest = st.tabs(["Risk Dashboard", "Create Portfolio", "Ingest Prices"])

with tab_ingest:
    st.subheader("Ingest NSE / Benchmark Prices")

    if "ingest_symbols" not in st.session_state:
        st.session_state["ingest_symbols"] = "^NSEI, RELIANCE.NS, TCS.NS"

    presets = {
        "Nifty Core": "^NSEI, RELIANCE.NS, TCS.NS",
        "Asian Paints + Bank": "^NSEI, ASIANPAINT.NS, HDFCBANK.NS",
        "Defensive Blend": "^NSEI, ITC.NS, SUNPHARMA.NS",
    }
    preset_cols = st.columns(len(presets))
    for col, (label, ticker_list) in zip(preset_cols, presets.items()):
        if col.button(label, use_container_width=True):
            st.session_state["ingest_symbols"] = ticker_list
            st.rerun()

    symbols_raw = st.text_input("Symbols (comma-separated)", key="ingest_symbols")
    period = st.selectbox("Lookback Period", ["1mo", "3mo", "6mo", "1y", "2y"], index=3)

    if st.button("Run Ingestion", type="primary"):
        symbols = [s.strip().upper() for s in symbols_raw.split(",") if s.strip()]
        if not symbols:
            st.warning("Enter at least one ticker symbol before running ingestion.")
        else:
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
            st.session_state.pop("last_risk_report", None)
            st.error(f"{resp.status_code}: {resp.text}")
        else:
            st.session_state["last_risk_report"] = {
                "portfolio_id": int(portfolio_id),
                "benchmark": benchmark.strip(),
                "data": resp.json(),
            }

    report = st.session_state.get("last_risk_report")
    if report is not None:
        data = report["data"]
        if data["observations"] < 60:
            st.warning(
                f"Only {data['observations']} return observations available; annualized return/alpha "
                "and tail VaR estimates will stabilize once you ingest 6mo-1y of history."
            )

        market_value = float(data["total_market_value"])
        ann_vol = float(data["annualized_volatility"])
        beta_val = data.get("beta")
        max_dd = float(data["drawdown"]["max_drawdown"])
        hist_var_95 = float(data["hist_var_95"])
        hist_var_99 = float(data["hist_var_99"])
        param_var_no_drift = float(data["param_var_95_no_drift"])
        param_var_drift = float(data["param_var_95_with_drift"])

        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Market Value (INR)", f"{market_value:,.2f}")
        c2.metric("Annualized Volatility", f"{ann_vol * 100:.2f}%")
        c3.metric("Beta vs Benchmark", "N/A" if beta_val is None else f"{float(beta_val):.2f}")
        c4.metric("Max Drawdown", f"{max_dd * 100:.2f}%")

        v1, v2, v3, v4 = st.columns(4)
        v1.metric("Hist VaR 95%", f"{hist_var_95 * 100:.2f}%")
        v2.metric("Hist VaR 99%", f"{hist_var_99 * 100:.2f}%")
        v3.metric("Param VaR 95% (no drift)", f"{param_var_no_drift * 100:.2f}%")
        v4.metric("Param VaR 95% (w/ drift)", f"{param_var_drift * 100:.2f}%")

        implied_var_inr = market_value * hist_var_95
        st.markdown(
            f'<div class="desk-note">'
            f"<strong>Desk readout:</strong> A one-day 95% historical tail event implies roughly "
            f"<strong>₹{implied_var_inr:,.0f}</strong> at risk on Portfolio #{report['portfolio_id']}. "
            f"Worst historical peak-to-trough drawdown in this sample: <strong>{max_dd * 100:.2f}%</strong>."
            f"</div>",
            unsafe_allow_html=True,
        )

        with st.expander("What-if shock simulator (beta approximation)", expanded=False):
            if beta_val is None:
                st.caption("Benchmark beta is unavailable for this run; shock simulation requires a valid benchmark series.")
            else:
                beta_num = float(beta_val)
                shock_pct = st.slider(
                    f"Assumed 1-day move in {report['benchmark']} (%)",
                    min_value=-10.0,
                    max_value=10.0,
                    value=-3.0,
                    step=0.5,
                )
                implied_port_move_pct = beta_num * shock_pct
                est_pnl_inr = market_value * (implied_port_move_pct / 100.0)
                st.caption(
                    f"Linear approximation using β = {beta_num:.2f}: "
                    f"a {shock_pct:+.1f}% move in {report['benchmark']} implies roughly "
                    f"**₹{est_pnl_inr:+,.0f}** ({implied_port_move_pct:+.2f}%) on this book."
                )

        st.markdown("**Holdings**")
        st.dataframe(pd.DataFrame(data["positions"]), use_container_width=True)