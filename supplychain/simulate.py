"""Synthetic ERP, fuel and bandwidth data.

Everything here is made up. The data is generated so that the analytics have
something to find: seasonal demand for malaria and diarrhoea medicines,
occasional stock-outs, generator overconsumption, unexplained fuel losses,
saturated satellite links and unusual night-time traffic.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .config import items_frame, sites_frame


def _season(dates: pd.DatetimeIndex, kind: str) -> np.ndarray:
    doy = dates.dayofyear.to_numpy()
    if kind == "malaria":        # rainy-season peak around early September
        return 1 + 0.9 * np.exp(-((doy - 245) ** 2) / (2 * 35 ** 2))
    if kind == "diarrhoea":      # peak around mid-July
        return 1 + 0.6 * np.exp(-((doy - 195) ** 2) / (2 * 40 ** 2))
    return np.ones(len(dates))


def simulate_inventory(cfg: dict, rng: np.random.Generator) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Daily stock and consumption per site and item, plus purchase orders.

    Each site reorders once a month with a simple rule that does not anticipate the
    rainy season, so stock-outs happen when demand rises: this is what the
    forecasting and planning models fix.
    """
    dates = pd.date_range(cfg["simulation"]["start"], cfg["simulation"]["end"], freq="D")
    n = len(dates)
    t = np.arange(n) / 365
    rows, orders = [], []
    for site in cfg["sites"]:
        for item in cfg["items"]:
            mean = item["daily_base"] * site["population"] * _season(dates, item["season"]) \
                * (1 + 0.06 * t)
            demand = rng.negative_binomial(8, 8 / (8 + mean))
            lead = item["lead_time_days"]
            stock = int(item["daily_base"] * site["population"] * (lead + 45))
            pipeline: list[tuple[int, int, int]] = []  # (arrival_day, qty, order_id)
            for d in range(n):
                arrivals = [p for p in pipeline if p[0] == d]
                received = sum(p[1] for p in arrivals)
                for p in arrivals:
                    orders[p[2]]["received_date"] = dates[d]
                pipeline = [p for p in pipeline if p[0] != d]
                stock += received
                used = min(stock, int(demand[d]))
                stock -= used
                if dates[d].day == 1:  # monthly review: order based on last 30 days only
                    recent = max(1.0, np.mean(demand[max(0, d - 30):d]) if d else mean[0])
                    target = recent * (lead + 40)
                    on_order = sum(p[1] for p in pipeline)
                    qty = int(max(0, target - stock - on_order))
                    if qty > 0:
                        delay = int(max(0, rng.normal(0, 7)))  # suppliers are often late
                        arrive = d + lead + delay
                        orders.append({
                            "order_id": f"PO-{site['name'][:3].upper()}-{item['code']}-{dates[d]:%Y%m}",
                            "site": site["name"], "item": item["code"], "order_date": dates[d],
                            "quantity": qty, "expected_date": dates[d] + pd.Timedelta(days=lead),
                            "received_date": pd.NaT,
                        })
                        pipeline.append((arrive, qty, len(orders) - 1))
                rows.append((dates[d], site["name"], item["code"], int(demand[d]), used,
                             int(demand[d]) - used, received, stock))
    inv = pd.DataFrame(rows, columns=["date", "site", "item", "demand", "consumed", "unmet",
                                      "received", "stock_on_hand"])
    return inv, pd.DataFrame(orders)


def simulate_fuel(cfg: dict, rng: np.random.Generator) -> pd.DataFrame:
    dates = pd.date_range(cfg["simulation"]["start"], cfg["simulation"]["end"], freq="D")
    n = len(dates)
    out = []
    for site in cfg["sites"]:
        base_hours = 7 if site["grid_power"] else 15
        hours = np.clip(rng.normal(base_hours, 2.5, n), 0, 24) * site["gensets"] ** 0.5
        hours = np.clip(hours, 0, 24)
        rate = site["genset_lph"] * site["gensets"] ** 0.5
        litres = hours * rate * rng.normal(1, 0.05, n)
        truth = np.array([""] * n, dtype=object)

        # Overconsumption episodes (leaks, poor maintenance, misuse): 1-3 days, +35-60%
        for _ in range(6):
            s = rng.integers(0, n - 3)
            k = rng.integers(1, 4)
            litres[s:s + k] *= rng.uniform(1.35, 1.6)
            truth[s:s + k] = "overconsumption"
        # Unexplained losses from the tank
        loss = np.zeros(n)
        for _ in range(3):
            s = rng.integers(0, n)
            loss[s] = rng.uniform(300, 800)
            truth[s] = "loss"

        stock = np.zeros(n)
        delivered = np.zeros(n)
        level = 8000.0
        due = -1
        for d in range(n):
            if d == due:
                delivered[d] = rng.uniform(6000, 9000)
                level += delivered[d]
                due = -1
            level = max(0.0, level - litres[d] - loss[d])
            if level < 3000 and due < 0:
                due = d + int(rng.integers(5, 12))
            stock[d] = level
        out.append(pd.DataFrame({
            "date": dates, "site": site["name"], "run_hours": hours.round(1),
            "litres_consumed": litres.round(1), "litres_delivered": delivered.round(0),
            "stock_litres": stock.round(0), "_truth": truth,
        }))
    return pd.concat(out, ignore_index=True)


def simulate_bandwidth(cfg: dict, rng: np.random.Generator, year: int = 2023) -> pd.DataFrame:
    """Hourly link utilisation for one year."""
    hours = pd.date_range(f"{year}-01-01", f"{year}-12-31 23:00", freq="h")
    n = len(hours)
    h = hours.hour.to_numpy()
    weekend = hours.dayofweek.to_numpy() >= 5
    profile = 0.25 + 0.55 * np.exp(-((h - 11) ** 2) / (2 * 3.5 ** 2)) \
        + 0.25 * np.exp(-((h - 16) ** 2) / (2 * 2 ** 2))
    profile = np.where(weekend, profile * 0.6, profile)
    out = []
    for site in cfg["sites"]:
        base = 0.55 if site["link"] == "VSAT" else 0.35
        growth = 1 + 0.15 * np.arange(n) / n
        util = base * profile * growth * rng.lognormal(0, 0.12, n)
        truth = np.array([""] * n, dtype=object)
        for _ in range(15):  # saturation episodes (big uploads, updates, video calls)
            s = rng.integers(0, n - 6)
            k = rng.integers(2, 7)
            util[s:s + k] = rng.uniform(0.93, 1.0, k)
            truth[s:s + k] = "saturation"
        for _ in range(5):   # unusual night traffic (malware, misconfigured backups)
            day = rng.integers(0, n // 24 - 1)
            s = day * 24 + int(rng.integers(0, 5))
            util[s:s + 3] = rng.uniform(0.6, 0.85, 3)
            truth[s:s + 3] = "unusual"
        util = np.clip(util, 0.01, 1.0)
        out.append(pd.DataFrame({
            "timestamp": hours, "site": site["name"], "capacity_mbps": site["capacity_mbps"],
            "utilisation": util.round(4),
            "traffic_gb": (util * site["capacity_mbps"] * 3600 / 8 / 1000).round(3),
            "_truth": truth,
        }))
    return pd.concat(out, ignore_index=True)


def simulate_all(cfg: dict) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(cfg["simulation"]["seed"])
    inventory, orders = simulate_inventory(cfg, rng)
    return {
        "inventory_daily": inventory,
        "purchase_orders": orders,
        "fuel_daily": simulate_fuel(cfg, rng),
        "bandwidth_hourly": simulate_bandwidth(cfg, rng),
        "sites": sites_frame(cfg),
        "items": items_frame(cfg),
    }
