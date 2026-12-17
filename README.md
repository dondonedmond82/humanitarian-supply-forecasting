# Humanitarian Supply Chain Forecasting and Anomaly Detection

Monitoring of ERP and bandwidth data to spot anomalies and waste in fuel and IT resources, with predictive inventory and procurement models for emergency supply chains. The GitHub repository reproduces the approach on synthetic data: Python time-series forecasting, anomaly detection and alert thresholds feeding Grafana-style dashboards.

- **Year:** 2023
- **Location:** Central African Republic
- **Client:** Médecins Sans Frontières (MSF)
- **Position held:** Information Systems & Communication Supervisor
- **Built with:** Python, Panel (HoloViz), hvPlot / Bokeh, pandas, scikit-learn, SQLite
- **Data:** 100% synthetic. No MSF, ERP, supplier, patient or staff data is included.
- **Author:** Edmond Dondon

---

## What it does

A **Panel web dashboard with secure sign-in** on top of an analytics pipeline:

1. **Synthetic data** for 7 field sites over two years (2022–2023):
   - **ERP stock data:** daily demand, consumption, stock and purchase orders for 6 essential items (ACT, malaria tests, ORS, amoxicillin, Ringer lactate, gloves), with rainy-season peaks and supplier delays.
   - **Fuel:** generator run hours, consumption, deliveries and tank readings.
   - **Bandwidth:** hourly utilisation of fibre and VSAT links.

   The generator deliberately adds problems to find: stock-outs, generator overconsumption, unexplained fuel losses, saturated links and unusual night-time traffic.
2. **Anomaly detection:**
   - **Fuel overconsumption:** litres per run hour compared with the site's 28-day median, using a robust z-score.
   - **Unexplained fuel losses:** tank readings that don't match consumption and deliveries.
   - **Link saturation:** runs of hours above 90% of capacity.
   - **Unusual traffic:** utilisation far above the usual level for that hour of the week.
   - **Multi-signal anomalies:** an Isolation Forest on daily fuel and network indicators together.
3. **Demand forecasting:** weekly forecasts for the next 13 weeks per site and item, from a log-linear model with trend and yearly seasonality, with 80% and 95% intervals. It is checked on the last 12 weeks against a "last month's average" rule.
4. **Inventory and procurement planning:** safety stock, reorder point, days of cover, expected stock-out date and suggested order quantity and value, at a 95% service level.
5. **Alert thresholds:** set in `config/alerts.yaml`, with severities from *critical* (stock-out risk) to *low*.
6. **Resource allocation:** monthly cost of fuel, connectivity and medical supplies per site and programme.

## Sign-in and security

- **Login page** with a custom design, show/hide password, Caps Lock warning and clear error messages.
- **No page or data is reachable without signing in.** Panel's `--auth-module` hook checks every request.
- **Passwords are never stored:** only salted PBKDF2-SHA256 hashes (310,000 iterations), in `config/users.json`.
- **Brute-force protection:** after 5 failed attempts in 15 minutes, the account is locked for 15 minutes.
- **Signed, HttpOnly, SameSite session cookie** that lasts 24 hours. The secret comes from `SUPPLY_COOKIE_SECRET`, or is generated once in `.secrets/`.
- **Redirects after sign-in stay on the site**, blocking open-redirect links.
- **Roles:** each user only sees the pages for their role (below).
- **Audit log:** every sign-in, failure, lock-out, sign-out and pipeline run goes to `data/audit_log.jsonl`. Admins can view it in the app.
- **Safety check:** the server refuses to listen on a network address while the demo passwords are unchanged.

| Role | Pages |
|---|---|
| `admin` | Overview, Supply & forecast, Fuel, IT & bandwidth, Resources, Alerts, Admin |
| `logistics` | Overview, Supply & forecast, Fuel, Resources, Alerts |
| `it` | Overview, IT & bandwidth, Resources, Alerts |
| `viewer` | Overview, Resources, Alerts |

### Demo accounts

Created automatically on first start. **Change these passwords before showing the app to anyone else.**

| User name | Password | Role |
|---|---|---|
| `admin` | `Admin#2023!` | admin |
| `logistics` | `Supply#2023!` | logistics |
| `itops` | `Network#2023!` | it |

```bash
python -m supplychain.users passwd admin                         # change a password
python -m supplychain.users add amina --role logistics --name "Amina K."
python -m supplychain.users remove itops
python -m supplychain.users list
```

## Dashboard pages

| Page | Content |
|---|---|
| **Overview** | Key figures (urgent alerts, stock-out risks, items to reorder, fuel lost or wasted, saturated link hours, forecast error), alerts by type, monthly costs, latest alerts |
| **Supply & forecast** | 13-week forecast with 80/95% intervals and past stock-out weeks; stock level against the reorder point and safety stock; the full procurement plan with a CSV download of suggested orders; forecast accuracy; stock-out history |
| **Fuel** | Fuel used vs expected for the run hours, overconsumption days, tank stock with deliveries and unexplained losses, the list of anomalies and their cost |
| **IT & bandwidth** | Hour-by-day utilisation heat map, daily traffic and saturated hours, saturation events, unusual traffic, link list |
| **Resources** | Cost by site, category and programme, and each site's share of the total |
| **Alerts** | Every alert, filterable by severity, category, site and text, with the thresholds in use |
| **Admin** | Users, the sign-in audit log and a button to run the pipeline again |

## Project structure

```
humanitarian-supply-forecasting/
├── app.py                      # Panel dashboard
├── run_app.bat                 # Windows launcher (double-click)
├── supplychain/
│   ├── serve.py                # starts `panel serve` with the login
│   ├── auth.py                 # login and logout handlers, session check
│   ├── security.py             # password hashing, users, lock-out, audit log
│   ├── users.py                # command line to manage accounts
│   ├── simulate.py             # synthetic ERP, fuel and bandwidth data
│   ├── anomalies.py            # fuel and IT anomaly detection
│   ├── forecast.py             # weekly demand forecasts
│   ├── inventory.py            # safety stock, reorder points, orders
│   ├── alerts.py               # alert thresholds
│   ├── pipeline.py             # runs everything and saves to SQLite
│   └── config.py
├── templates/login.html        # sign-in page
├── assets/favicon.svg
├── config/
│   ├── settings.yaml           # sites, items, prices, planning settings
│   └── alerts.yaml             # alert thresholds and severities
├── data/                       # database and audit log (created on first run)
├── tests/                      # pytest tests
└── requirements.txt
```

## Getting started

### Windows

Install **Python 3.10 or newer** from https://www.python.org/downloads/ (tick *Add python.exe to PATH*), then **double-click `run_app.bat`**. The first time, it creates a `.venv` environment and installs the requirements, which takes a few minutes. It then opens http://localhost:5006. Sign in with a demo account.

```powershell
.\run_app.bat            # start the dashboard
.\run_app.bat refresh    # rebuild the synthetic data, then start
.\run_app.bat passwd     # change a password
.\run_app.bat users      # list accounts
.\run_app.bat test       # run the tests
```

### Any system

```bash
python -m venv .venv
# Windows: .venv\Scripts\Activate.ps1     Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt

python -m supplychain.pipeline        # create the data (optional: done on first start)
python -m supplychain.serve           # http://localhost:5006
```

Options: `--port 8080`, `--no-show` (don't open the browser), `--refresh-data`. To make the app reachable from other computers, change the demo passwords first, then run `python -m supplychain.serve --address 0.0.0.0 --allow-websocket-origin your-server:5006`, preferably behind HTTPS.

### Tests

```bash
pytest
```

24 tests cover password hashing, the user store and validation, lock-out timing, redirect safety, detection of the injected fuel losses and overconsumption (with a false-alarm limit), saturation events, forecast accuracy against the naive rule, seasonality, the safety stock formula, and saving and loading the database.

## Methods

| Topic | Method |
|---|---|
| Fuel overconsumption | Litres per run hour, robust z-score against the previous 28 days (median and MAD) above 3 |
| Fuel loss | Previous stock − current stock − consumption + deliveries above 150 L |
| Link saturation | 2 or more consecutive hours at or above 90% utilisation; alerts from 3 hours |
| Unusual traffic | Robust z-score above 4 against the same site and hour of the week, at least 50% utilisation |
| Multi-signal anomaly | Isolation Forest on standardised daily site indicators (top 2%) |
| Forecast | log(1 + weekly demand) ~ trend + 2 yearly Fourier harmonics; intervals from the residual spread |
| Safety stock | z × σ<sub>daily demand</sub> × √(lead time), z = 1.645 for 95% |
| Reorder point | forecast demand during the lead time + safety stock |
| Suggested order | forecast demand over (lead time + 30-day review period) + safety stock − stock − open orders |

On the synthetic data, the forecast error over the last 12 weeks is about **15%**, against **36%** for the "last month's average" rule. All 21 simulated fuel losses are detected.

## Background

This project reproduces work done in 2023 as Information Systems & Communication Supervisor for Médecins Sans Frontières in the Central African Republic: developing dashboards, implementing Grafana alerts, producing procurement forecasts and improving transparency in resource allocation.

All data in this repository is synthetic. It does not contain or reproduce any MSF information, and the site names are used only as locations.

## Contact

Edmond Dondon, Information Systems & Data Specialist, Central African Republic
GitHub: [dondonedmond82](https://github.com/dondonedmond82)
