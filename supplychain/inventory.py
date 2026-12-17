"""Inventory and procurement planning from the forecasts."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
from scipy.stats import norm

STATUS_ORDER = ["stock-out risk", "reorder now", "ok"]


def plan(inv: pd.DataFrame, orders: pd.DataFrame, forecasts: pd.DataFrame, items: pd.DataFrame,
         service_level: float = 0.95, review_days: int = 30) -> pd.DataFrame:
    """Safety stock, reorder point, days of cover and suggested order for each site and item.

    - safety stock = z x daily demand SD x sqrt(lead time)
    - reorder point = expected demand during the lead time + safety stock
    - suggested order = demand over (lead time + review period) + safety stock
                        - stock on hand - stock already on order
    """
    z = float(norm.ppf(service_level))
    today = inv["date"].max()
    recent = inv[inv["date"] > today - pd.Timedelta(days=84)]
    sd = recent.groupby(["site", "item"])["demand"].std().rename("daily_sd")
    stock = inv[inv["date"] == today].set_index(["site", "item"])["stock_on_hand"]
    open_po = orders[orders["received_date"].isna()] if len(orders) else orders
    on_order = open_po.groupby(["site", "item"])["quantity"].sum() if len(open_po) else pd.Series(dtype=float)
    item_info = items.set_index("code")

    rows = []
    for (site, item), f in forecasts.groupby(["site", "item"]):
        f = f.sort_values("week")
        daily = np.repeat(f["forecast"].to_numpy() / 7, 7)  # daily forecast for the horizon
        lead = int(item_info.loc[item, "lead_time_days"])
        horizon = min(len(daily), lead + review_days)
        lt_demand = daily[:lead].sum() if lead <= len(daily) else daily.mean() * lead
        cover_demand = daily[:horizon].sum() if horizon <= len(daily) else daily.mean() * (lead + review_days)
        sd_d = float(sd.get((site, item), 0) or 0)
        safety = z * sd_d * math.sqrt(lead)
        rop = lt_demand + safety
        soh = float(stock.get((site, item), 0))
        oo = float(on_order.get((site, item), 0)) if len(on_order) else 0.0
        cum = np.cumsum(daily)
        days_cover = int(np.searchsorted(cum, soh)) if soh < cum[-1] else len(daily)
        order_qty = max(0.0, cover_demand + safety - soh - oo)
        if soh + oo < lt_demand:
            status = "stock-out risk"
        elif soh + oo < rop:
            status = "reorder now"
        else:
            status = "ok"
        unit_cost = float(item_info.loc[item, "unit_cost_xaf"])
        rows.append({
            "site": site, "item": item, "item_name": item_info.loc[item, "name"],
            "unit": item_info.loc[item, "unit"], "stock_on_hand": soh, "on_order": oo,
            "avg_daily_forecast": float(daily[:28].mean()), "lead_time_days": lead,
            "safety_stock": round(safety), "reorder_point": round(rop),
            "days_of_cover": days_cover,
            "stockout_date": (today + pd.Timedelta(days=days_cover)) if days_cover < len(daily) else pd.NaT,
            "suggested_order": int(math.ceil(order_qty)),
            "order_value_xaf": int(math.ceil(order_qty) * unit_cost),
            "status": status,
        })
    out = pd.DataFrame(rows)
    out["_o"] = out["status"].map({s: i for i, s in enumerate(STATUS_ORDER)})
    return out.sort_values(["_o", "site", "item"]).drop(columns="_o").reset_index(drop=True)


def stockout_history(inv: pd.DataFrame) -> pd.DataFrame:
    """Days with unmet demand per site and item and month."""
    m = inv.assign(month=inv["date"].dt.to_period("M").dt.to_timestamp())
    return (m.groupby(["site", "item", "month"])
            .agg(stockout_days=("unmet", lambda s: int((s > 0).sum())), unmet=("unmet", "sum"),
                 demand=("demand", "sum"))
            .reset_index())
