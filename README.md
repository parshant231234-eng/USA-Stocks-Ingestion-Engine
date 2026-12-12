# USA-Stocks-Ingestion-Engine

Public autonomous cloud ingestion engine for **US Equities (NYSE / NASDAQ)** 1-minute historical market data.

> **Architecture:** This **single public repository** executes on GitHub Actions (free unlimited minutes) and pushes standardized 1-minute OHLCV CSV files directly into **private data vault repositories** (`30 companies per private repository`).

---

## ⚙️ Automated US Post-Market Schedule (Mon–Fri)

| Trigger | UTC Time | US Eastern (EST / EDT) | IST | Role |
|:---|:---:|:---:|:---:|:---|
| **Primary** | `21:15 UTC` | 16:15 EST / 17:15 EDT | 02:45 IST | Post-market close capture |
| **Backup 1** | `22:15 UTC` | 17:15 EST / 18:15 EDT | 03:45 IST | 1-hour reconciliation safety net |
| **Backup 2** | `23:15 UTC` | 18:15 EST / 19:15 EDT | 04:45 IST | 2-hour safety net |
| **Backup 3** | `00:15 UTC (Tue–Sat)` | 19:15 EST / 20:15 EDT | 05:45 IST | 3-hour safety net |

---

## 📦 Active Private Data Vaults

- **Deployed Private Vaults:** 9 repositories (`30 companies` max each)
- **Active US Equities Tracked:** 270 companies
- **Target Universe:** 2,582 US Equities (deployed in rate-limit-safe waves)
- **Data Path Inside Each Private Vault:** `<SYMBOL>/1m/<YYYY>/<MM>/<SYMBOL>_1m_<YYYY-MM-DD>.csv`
- **Schema:** `timestamp,datetime_utc,open,high,low,close,volume` (strict `int64` whole-share volume)
