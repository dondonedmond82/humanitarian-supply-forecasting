# Humanitarian Supply Chain Forecasting and Anomaly Detection

Monitoring of ERP and bandwidth data to spot anomalies and waste in fuel and IT resources, with predictive inventory and procurement models for emergency supply chains. The GitHub repository reproduces the approach on synthetic data: Python time-series forecasting, anomaly detection and alert thresholds feeding Grafana-style dashboards.

- **Year:** 2023
- **Location:** Central African Republic
- **Client:** Médecins Sans Frontières (MSF)
- **Position held:** Information Systems & Communication Supervisor
- **Data:** 100% synthetic. No MSF, ERP, supplier or staff data is included.
- **Author:** Edmond Dondon

---

## Features

- **Data collection:** daily exports from the ERP (stock movements, fuel deliveries and consumption, purchase orders) and from network monitoring (bandwidth use per site and link), combined into one time-series database.
- **Anomaly detection:**
  - **Fuel:** consumption out of line with generator run hours or vehicle mileage, sudden drops in stock between deliveries, and deliveries that don't match orders.
  - **IT resources:** bandwidth peaks or drops, links saturated for long periods, and sites using much more data than usual.
  - **Methods:** rolling z-scores and seasonal decomposition (STL) for single series, and Isolation Forest for patterns across several measures.
- **Forecasting:** weekly demand forecasts for key items (medicines, medical supplies, fuel) with seasonal models (SARIMA / Prophet-style), with prediction intervals for planning.
- **Inventory and procurement planning:** safety stock, reorder points and suggested order quantities from the forecasts, supplier lead times and service level targets, plus warnings for items at risk of stock-out before the next delivery.
- **Alert thresholds:** configurable rules (stock below reorder point, anomaly score above a limit, bandwidth over 90% of capacity) that raise alerts and feed the dashboards.
- **Grafana-style dashboards:** stock levels and days of cover, forecast vs actual demand, fuel use per site, bandwidth per link, and an alert panel.
- **Transparency in resource allocation:** consumption and cost per site and per programme, so field and coordination teams see where resources go.

## Tech stack

| Layer | Tools |
|---|---|
| Processing | Python, pandas, NumPy |
| Forecasting | statsmodels (SARIMA, STL), Prophet-style models |
| Anomaly detection | rolling z-scores, STL residuals, scikit-learn (Isolation Forest) |
| Storage | PostgreSQL or SQLite |
| Dashboards and alerts | Grafana (provisioned dashboards and alert rules) |
| Containers | Docker Compose (database + Grafana) |
| Quality | pytest, Git/GitHub |

## Project structure

```
humanitarian-supply-forecasting/
├── config/
│   ├── sites.yaml              # field sites, generators, network links
│   ├── items.yaml              # tracked items, lead times, service levels
│   └── alerts.yaml             # alert thresholds
├── data/
│   └── synthetic/              # generated ERP and bandwidth data
├── src/
│   ├── simulate.py             # creates the synthetic ERP and bandwidth data
│   ├── ingest.py               # loads the exports into the database
│   ├── anomalies.py            # fuel and IT anomaly detection
│   ├── forecast.py             # demand forecasting
│   ├── inventory.py            # safety stock, reorder points, order quantities
│   ├── alerts.py               # threshold checks
│   └── run.py                  # runs the whole pipeline
├── grafana/
│   ├── dashboards/             # dashboard definitions (JSON)
│   └── provisioning/           # data source and alert provisioning
├── notebooks/                  # exploration and model evaluation
├── tests/                      # automated tests
├── docker-compose.yml          # PostgreSQL + Grafana
├── requirements.txt
└── README.md
```

## Getting started

### 1. Clone the repository

```bash
git clone https://github.com/dondonedmond82/humanitarian-supply-forecasting.git
cd humanitarian-supply-forecasting
```

### 2. Create an environment and install the requirements

**Windows (PowerShell)**

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**Linux / macOS**

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Create the synthetic data and run the pipeline

```bash
python -m src.simulate
python -m src.run
```

The pipeline loads the data, detects anomalies, makes the forecasts, calculates reorder points and order suggestions, checks the alert thresholds and saves the results to the database.

### 4. Start the dashboards

```bash
docker compose up -d
```

Open http://localhost:3000 (Grafana, default login `admin` / `admin`; change it on first login). The dashboards and the database connection are set up automatically.

### 5. Run the tests

```bash
pytest
```

## Alert thresholds

Set in `config/alerts.yaml`. Examples:

| Alert | Rule |
|---|---|
| Stock-out risk | Forecast demand until the next delivery is higher than the stock on hand |
| Below reorder point | Stock on hand under the reorder point |
| Fuel anomaly | Daily consumption more than 3 robust standard deviations from the expected value for the generator's run hours |
| Fuel stock drop | Stock falls between two readings with no matching consumption |
| Bandwidth saturation | Link used above 90% of capacity for more than 2 hours |
| Unusual data use | Site traffic flagged by the anomaly model |

## Inventory method

For each item and site:

- **Safety stock** = z × σ<sub>demand</sub> × √(lead time), where z comes from the target service level (for example 95% → 1.65).
- **Reorder point** = expected demand during the lead time + safety stock.
- **Suggested order** = enough to cover forecast demand until the next planned delivery plus safety stock, minus stock on hand and stock already ordered.

## Background

This project reproduces work done in 2023 as Information Systems & Communication Supervisor for Médecins Sans Frontières in the Central African Republic: building dashboards, setting up Grafana alerts, producing procurement forecasts and improving transparency in how resources were allocated.

All data in this repository is synthetic. It does not contain or reproduce any MSF information.

## Contact

Edmond Dondon, Information Systems & Data Specialist, Central African Republic
GitHub: [dondonedmond82](https://github.com/dondonedmond82)
