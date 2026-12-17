"""Anomaly detection for fuel and IT resources."""

from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

MAD_SCALE = 1.4826  # makes the median absolute deviation comparable to a standard deviation


def rolling_robust_z(x: pd.Series, window: int = 28, min_periods: int = 10) -> pd.Series:
    """How far each value is from the median of the previous `window` values, in robust SDs."""
    past = x.shift(1)
    med = past.rolling(window, min_periods=min_periods).median()
    mad = (past - med).abs().rolling(window, min_periods=min_periods).median()
    scale = (MAD_SCALE * mad).replace(0, np.nan)
    return (x - med) / scale


def fuel_anomalies(fuel: pd.DataFrame, rules: dict) -> pd.DataFrame:
    """Adds per-day indicators and flags to the fuel table."""
    out = []
    for site, g in fuel.sort_values("date").groupby("site"):
        g = g.copy()
        g["litres_per_hour"] = g["litres_consumed"] / g["run_hours"].where(g["run_hours"] > 0.5)
        g["expected_lph"] = g["litres_per_hour"].shift(1).rolling(28, min_periods=10).median()
        g["lph_robust_z"] = rolling_robust_z(g["litres_per_hour"])
        g["expected_litres"] = g["expected_lph"] * g["run_hours"]
        # Stock should fall by exactly what was consumed (plus deliveries)
        g["unexplained_loss"] = (g["stock_litres"].shift(1) - g["stock_litres"]
                                 - g["litres_consumed"] + g["litres_delivered"]).clip(lower=0)
        g.loc[g.index[0], "unexplained_loss"] = 0
        g["overconsumption"] = g["lph_robust_z"] > rules["fuel"]["robust_z"]
        g["fuel_loss"] = g["unexplained_loss"] > rules["fuel"]["unexplained_loss_litres"]
        g["excess_litres"] = np.where(g["overconsumption"],
                                      (g["litres_consumed"] - g["expected_litres"]).clip(lower=0), 0)
        out.append(g)
    return pd.concat(out, ignore_index=True)


def saturation_events(bw: pd.DataFrame, rules: dict) -> pd.DataFrame:
    """Runs of consecutive hours with utilisation at or above the saturation level."""
    level = rules["bandwidth"]["saturation_utilisation"]
    min_h = rules["bandwidth"]["saturation_min_hours"]
    events = []
    for site, g in bw.sort_values("timestamp").groupby("site"):
        hot = (g["utilisation"] >= level).to_numpy()
        ts = g["timestamp"].to_numpy()
        util = g["utilisation"].to_numpy()
        start = None
        for i, flag in enumerate(np.append(hot, False)):
            if flag and start is None:
                start = i
            elif not flag and start is not None:
                if i - start >= min_h:
                    events.append({"site": site, "start": pd.Timestamp(ts[start]),
                                   "end": pd.Timestamp(ts[i - 1]) + pd.Timedelta(hours=1),
                                   "hours": i - start, "peak_utilisation": float(util[start:i].max())})
                start = None
    return pd.DataFrame(events, columns=["site", "start", "end", "hours", "peak_utilisation"])


def unusual_traffic(bw: pd.DataFrame, rules: dict) -> pd.DataFrame:
    """Hours far above the usual utilisation for that site and hour of the week."""
    b = bw.copy()
    b["how"] = b["timestamp"].dt.dayofweek * 24 + b["timestamp"].dt.hour
    grp = b.groupby(["site", "how"])["utilisation"]
    b["usual"] = grp.transform("median")
    b["mad"] = grp.transform(lambda s: (s - s.median()).abs().median())
    b["robust_z"] = (b["utilisation"] - b["usual"]) / (MAD_SCALE * b["mad"]).replace(0, np.nan)
    sat = rules["bandwidth"]["saturation_utilisation"]
    flag = (b["robust_z"] > rules["bandwidth"]["unusual_robust_z"]) \
        & (b["utilisation"] >= rules["bandwidth"]["unusual_min_utilisation"]) \
        & (b["utilisation"] < sat)
    return b.loc[flag, ["site", "timestamp", "utilisation", "usual", "robust_z"]].reset_index(drop=True)


def daily_bandwidth(bw: pd.DataFrame, rules: dict) -> pd.DataFrame:
    level = rules["bandwidth"]["saturation_utilisation"]
    b = bw.assign(date=bw["timestamp"].dt.normalize(), hot=bw["utilisation"] >= level)
    return (b.groupby(["site", "date"])
            .agg(traffic_gb=("traffic_gb", "sum"), mean_utilisation=("utilisation", "mean"),
                 peak_utilisation=("utilisation", "max"), saturated_hours=("hot", "sum"))
            .reset_index())


def multi_signal(fuel_flags: pd.DataFrame, bw_daily: pd.DataFrame, rules: dict,
                 seed: int = 0) -> pd.DataFrame:
    """Isolation Forest on daily site indicators (fuel and network together)."""
    df = fuel_flags.merge(bw_daily, on=["site", "date"], how="inner")
    feats = ["litres_per_hour", "unexplained_loss", "traffic_gb", "saturated_hours", "run_hours"]
    df = df.dropna(subset=feats).copy()
    if df.empty:
        return df.assign(anomaly_score=[], multi_signal=[])
    # compare each site with itself: standardise within site
    z = df.groupby("site")[feats].transform(lambda s: (s - s.mean()) / (s.std() or 1))
    model = IsolationForest(n_estimators=200, contamination=rules["multi_signal"]["contamination"],
                            random_state=seed)
    model.fit(z)
    df["anomaly_score"] = -model.score_samples(z)
    df["multi_signal"] = model.predict(z) == -1
    return df[["site", "date", "anomaly_score", "multi_signal"] + feats]
