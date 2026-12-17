"""Run everything: simulate -> detect -> forecast -> plan -> alert -> save (SQLite).

    python -m supplychain.pipeline
"""

from __future__ import annotations

import sqlite3
import sys
import time
from pathlib import Path

import pandas as pd

from . import alerts, anomalies, forecast, inventory, simulate
from .config import DB_PATH, alert_rules, settings


def costs_by_month(fuel: pd.DataFrame, inv: pd.DataFrame, items: pd.DataFrame,
                   sites: pd.DataFrame, fuel_price: float) -> pd.DataFrame:
    """Monthly cost per site and category, for resource allocation."""
    month = lambda d: d.dt.to_period("M").dt.to_timestamp()  # noqa: E731
    f = (fuel.assign(month=month(fuel["date"]), cost=fuel["litres_consumed"] * fuel_price)
         .groupby(["site", "month"])["cost"].sum().reset_index().assign(category="Fuel"))
    c = inv.merge(items[["code", "unit_cost_xaf"]], left_on="item", right_on="code")
    s = (c.assign(month=month(c["date"]), cost=c["consumed"] * c["unit_cost_xaf"])
         .groupby(["site", "month"])["cost"].sum().reset_index().assign(category="Medical supplies"))
    months = sorted(f["month"].unique())
    it = pd.DataFrame([(r.name, m, r.it_cost_xaf_month) for r in sites.itertuples() for m in months],
                      columns=["site", "month", "cost"]).assign(category="IT & connectivity")
    out = pd.concat([f, s, it], ignore_index=True)
    out = out.merge(sites[["name", "programme"]], left_on="site", right_on="name").drop(columns="name")
    out["cost"] = out["cost"].round(0)
    return out


def run(db_path: Path = DB_PATH, quiet: bool = False) -> dict[str, int]:
    t0 = time.perf_counter()
    cfg, rules = settings(), alert_rules()
    say = (lambda *a: None) if quiet else print

    say("Simulating ERP, fuel and bandwidth data...")
    data = simulate.simulate_all(cfg)
    inv, orders = data["inventory_daily"], data["purchase_orders"]
    fuel, bw = data["fuel_daily"], data["bandwidth_hourly"]

    say("Detecting anomalies...")
    fuel_flags = anomalies.fuel_anomalies(fuel, rules)
    sat = anomalies.saturation_events(bw, rules)
    unusual = anomalies.unusual_traffic(bw, rules)
    bw_daily = anomalies.daily_bandwidth(bw, rules)
    multi = anomalies.multi_signal(fuel_flags, bw_daily, rules, seed=cfg["simulation"]["seed"])

    say("Forecasting demand and planning orders...")
    weekly = forecast.weekly_demand(inv)
    fc, acc = forecast.forecast_all(weekly, cfg["planning"]["forecast_weeks"])
    plan = inventory.plan(inv, orders, fc, data["items"], cfg["planning"]["service_level"],
                          cfg["planning"]["review_period_days"])
    stockouts = inventory.stockout_history(inv)

    say("Building alerts and cost tables...")
    alert_table = alerts.build_alerts(fuel_flags, sat, unusual, multi, plan, data["items"], rules)
    costs = costs_by_month(fuel, inv, data["items"], data["sites"],
                           cfg["simulation"]["fuel_price_xaf_per_litre"])

    tables = {
        "sites": data["sites"], "items": data["items"], "inventory_daily": inv,
        "purchase_orders": orders, "weekly_demand": weekly, "forecasts": fc,
        "forecast_accuracy": acc, "inventory_plan": plan, "stockout_history": stockouts,
        "fuel_daily": fuel_flags.drop(columns="_truth"), "bandwidth_hourly": bw.drop(columns="_truth"),
        "bandwidth_daily": bw_daily, "saturation_events": sat, "unusual_traffic": unusual,
        "multi_signal": multi, "alerts": alert_table, "costs_monthly": costs,
    }
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = db_path.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    with sqlite3.connect(tmp) as con:
        for name, df in tables.items():
            df.to_sql(name, con, index=False)
    tmp.replace(db_path)
    counts = {k: len(v) for k, v in tables.items()}
    say(f"Saved {len(tables)} tables to {db_path} in {time.perf_counter() - t0:.1f} s "
        f"({len(alert_table)} alerts).")
    return counts


DATE_COLUMNS = {
    "inventory_daily": ["date"], "purchase_orders": ["order_date", "expected_date", "received_date"],
    "weekly_demand": ["week"], "forecasts": ["week"], "inventory_plan": ["stockout_date"],
    "stockout_history": ["month"], "fuel_daily": ["date"], "bandwidth_hourly": ["timestamp"],
    "bandwidth_daily": ["date"], "saturation_events": ["start", "end"],
    "unusual_traffic": ["timestamp"], "multi_signal": ["date"], "alerts": ["time"],
    "costs_monthly": ["month"],
}


# SQLite stores booleans as 0/1
BOOL_COLUMNS = {
    "fuel_daily": ["overconsumption", "fuel_loss"], "multi_signal": ["multi_signal"],
    "sites": ["grid_power"],
}


def load_tables(db_path: Path = DB_PATH) -> dict[str, pd.DataFrame]:
    if not db_path.exists():
        run(db_path, quiet=True)
    with sqlite3.connect(db_path) as con:
        names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        tables = {n: pd.read_sql(f'SELECT * FROM "{n}"', con, parse_dates=DATE_COLUMNS.get(n))
                  for n in names}
    for name, cols in BOOL_COLUMNS.items():
        for c in cols:
            if name in tables and c in tables[name]:
                tables[name][c] = tables[name][c].astype(bool)
    return tables


if __name__ == "__main__":
    run()
    sys.exit(0)
