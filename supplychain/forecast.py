"""Weekly demand forecasting.

A log-linear regression with a trend and yearly seasonality (Fourier terms) is
fitted per site and item. It captures the rainy-season peaks of malaria and
diarrhoea medicines and gives prediction intervals for planning. The model is
evaluated on the last 12 weeks before producing the forecast.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

HARMONICS = 2
Z80, Z95 = 1.2816, 1.96


def weekly_demand(inv: pd.DataFrame) -> pd.DataFrame:
    w = inv.assign(week=inv["date"] - pd.to_timedelta(inv["date"].dt.dayofweek, unit="D"))
    return (w.groupby(["site", "item", "week"])
            .agg(demand=("demand", "sum"), consumed=("consumed", "sum"), unmet=("unmet", "sum"),
                 days=("date", "nunique"))
            .reset_index()
            .query("days == 7")
            .drop(columns="days"))


def _design(t: np.ndarray, week_of_year: np.ndarray) -> np.ndarray:
    cols = [np.ones_like(t, dtype=float), t / 52.0]
    for k in range(1, HARMONICS + 1):
        cols += [np.sin(2 * np.pi * k * week_of_year / 52.18),
                 np.cos(2 * np.pi * k * week_of_year / 52.18)]
    return np.column_stack(cols)


def fit_predict(weeks: pd.Series, values: pd.Series, future: pd.DatetimeIndex) -> pd.DataFrame:
    """Fit on (weeks, values) and predict `future` weeks."""
    t0 = weeks.min()
    t = ((weeks - t0).dt.days / 7).to_numpy(float)
    y = np.log1p(values.to_numpy(float))
    X = _design(t, weeks.dt.isocalendar().week.to_numpy(float))
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ beta
    sigma = float(np.std(resid, ddof=X.shape[1])) if len(y) > X.shape[1] else 0.3
    tf = ((future - t0).days / 7).to_numpy(float)
    Xf = _design(tf, future.isocalendar().week.to_numpy(float))
    mu = Xf @ beta
    smear = np.exp(sigma ** 2 / 2)  # correct the bias of back-transforming from logs
    return pd.DataFrame({
        "week": future,
        "forecast": np.expm1(mu) * smear,
        "lower80": np.expm1(mu - Z80 * sigma), "upper80": np.expm1(mu + Z80 * sigma),
        "lower95": np.expm1(mu - Z95 * sigma), "upper95": np.expm1(mu + Z95 * sigma),
    }).assign(**{c: lambda d, c=c: d[c].clip(lower=0) for c in
                 ["forecast", "lower80", "upper80", "lower95", "upper95"]})


def mape(actual: np.ndarray, pred: np.ndarray) -> float:
    actual = np.asarray(actual, float)
    pred = np.asarray(pred, float)
    mask = actual > 0
    return float(np.mean(np.abs(actual[mask] - pred[mask]) / actual[mask])) if mask.any() else np.nan


def forecast_all(weekly: pd.DataFrame, horizon: int = 13, backtest_weeks: int = 12
                 ) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Returns (forecasts, accuracy) for every site and item."""
    fc, acc = [], []
    for (site, item), g in weekly.sort_values("week").groupby(["site", "item"]):
        last = g["week"].max()
        future = pd.date_range(last + pd.Timedelta(weeks=1), periods=horizon, freq="7D")
        fc.append(fit_predict(g["week"], g["demand"], future).assign(site=site, item=item))
        train, test = g.iloc[:-backtest_weeks], g.iloc[-backtest_weeks:]
        if len(train) >= 26:
            bt = fit_predict(train["week"], train["demand"], pd.DatetimeIndex(test["week"]))
            naive = np.repeat(train["demand"].tail(4).mean(), len(test))  # last-month average
            acc.append({"site": site, "item": item,
                        "mape_model": mape(test["demand"], bt["forecast"]),
                        "mape_naive": mape(test["demand"], naive)})
    return pd.concat(fc, ignore_index=True), pd.DataFrame(acc)
