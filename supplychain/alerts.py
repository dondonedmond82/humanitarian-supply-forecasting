"""Alert thresholds: turn detections and plans into alerts for the dashboard."""

from __future__ import annotations

import pandas as pd

SEVERITY_ORDER = ["critical", "high", "medium", "low"]


def build_alerts(fuel_flags: pd.DataFrame, sat_events: pd.DataFrame, unusual: pd.DataFrame,
                 multi: pd.DataFrame, planning: pd.DataFrame, items: pd.DataFrame,
                 rules: dict) -> pd.DataFrame:
    sev = rules["severity"]
    names = items.set_index("code")["name"]
    rows = []

    for r in fuel_flags[fuel_flags["overconsumption"]].itertuples():
        rows.append((r.date, r.site, "Fuel", "fuel overconsumption",
                     f"{r.litres_consumed:.0f} L used for {r.run_hours:.1f} run hours "
                     f"({r.litres_per_hour:.1f} L/h, usual {r.expected_lph:.1f} L/h): "
                     f"about {r.excess_litres:.0f} L more than expected"))
    for r in fuel_flags[fuel_flags["fuel_loss"]].itertuples():
        rows.append((r.date, r.site, "Fuel", "fuel loss",
                     f"{r.unexplained_loss:.0f} L missing from the tank, not explained by "
                     f"consumption or deliveries"))
    min_h = rules["bandwidth"]["alert_min_hours"]
    for r in sat_events[sat_events["hours"] >= min_h].itertuples():
        rows.append((r.start, r.site, "IT", "bandwidth saturation",
                     f"Link above {rules['bandwidth']['saturation_utilisation']:.0%} for {r.hours} h "
                     f"(peak {r.peak_utilisation:.0%}) from {r.start:%H:%M}"))
    if len(unusual):
        u = unusual.assign(date=unusual["timestamp"].dt.normalize())
        for (site, date), g in u.groupby(["site", "date"]):
            rows.append((g["timestamp"].min(), site, "IT", "unusual traffic",
                         f"{len(g)} hour(s) of unusual traffic (up to {g['utilisation'].max():.0%} "
                         f"of capacity, usually {g['usual'].mean():.0%}) from "
                         f"{g['timestamp'].min():%H:%M}"))
    for r in multi[multi["multi_signal"]].itertuples():
        rows.append((r.date, r.site, "Fuel & IT", "multi-signal anomaly",
                     f"Unusual combination of fuel use and network activity (score {r.anomaly_score:.2f})"))
    for r in planning[planning["status"].isin(rules["inventory"]["alert_on"])].itertuples():
        when = f"runs out around {r.stockout_date:%d %b %Y}" if pd.notna(r.stockout_date) \
            else "below reorder point"
        rows.append((pd.NaT, r.site, "Supply", r.status,
                     f"{names[r.item]}: {r.stock_on_hand:,.0f} {r.unit} in stock "
                     f"({r.days_of_cover} days of cover, lead time {r.lead_time_days} days), {when}. "
                     f"Suggested order: {r.suggested_order:,} {r.unit}"))

    alerts = pd.DataFrame(rows, columns=["time", "site", "category", "type", "message"])
    # Supply alerts are dated on the day of the plan (the last day of data)
    alerts["time"] = alerts["time"].fillna(fuel_flags["date"].max())
    alerts["severity"] = alerts["type"].map(sev).fillna("low")
    alerts["_s"] = alerts["severity"].map({s: i for i, s in enumerate(SEVERITY_ORDER)})
    alerts = alerts.sort_values(["time", "_s"], ascending=[False, True]).drop(columns="_s")
    return alerts.reset_index(drop=True)
