## Live Demo
* **UI Dashboard:** https://portfolio-risk-ui.onrender.com
* **API & Swagger Docs:** https://portfolio-risk-api-8pfl.onrender.com/docs

> **Note:** Both services run on Render's free tier and spin down after inactivity, so the first request may take ~50+ seconds to wake up.

## Architecture
`Streamlit UI (Render)` → `FastAPI (Render, Singapore)` → `Neon PostgreSQL (pooled, ap-southeast-1)`

* **Backend (`backend/`):** FastAPI, SQLAlchemy, `psycopg[binary]`, yfinance/NSE data ingestion, CORS restricted to the UI origin.
* **Frontend (`frontend/`):** Streamlit dashboard wired via `API_BASE_URL` for price ingestion, portfolio creation, and risk reporting.
* **Risk Metrics:** Annualized volatility, beta vs. `^NSEI`, max drawdown, historical VaR (95% / 99%), and parametric VaR (95%, with and without drift).