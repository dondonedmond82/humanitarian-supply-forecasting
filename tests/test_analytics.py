import math

import numpy as np
import pandas as pd
import pytest
from scipy.stats import norm

from supplychain import anomalies, forecast, inventory, pipeline, simulate
from supplychain.config import alert_rules, settings


@pytest.fixture(scope="module")
def cfg():
    return settings()


@pytest.fixture(scope="module")
def rules():
    return alert_rules()


@pytest.fixture(scope="module")
def data(cfg):
    return simulate.simulate_all(cfg)


def test_simulation_is_reproducible(cfg):
    a = simulate.simulate_all(cfg)["fuel_daily"]
    b = simulate.simulate_all(cfg)["fuel_daily"]
    pd.testing.assert_frame_equal(a, b)


def test_fuel_losses_are_found(data, rules):
    f = anomalies.fuel_anomalies(data["fuel_daily"], rules)
    truth = f["_truth"] == "loss"
    recall = (f.loc[truth, "fuel_loss"]).mean()
    assert recall >= 0.9
    # few false alarms: almost every flagged loss is a real one
    assert truth[f["fuel_loss"]].mean() >= 0.9


def test_overconsumption_is_found(data, rules):
    f = anomalies.fuel_anomalies(data["fuel_daily"], rules)
    truth = f["_truth"] == "overconsumption"
    assert f.loc[truth, "overconsumption"].mean() >= 0.6
    assert f.loc[~truth, "overconsumption"].mean() <= 0.02


def test_saturation_events(rules):
    ts = pd.date_range("2023-01-01", periods=10, freq="h")
    bw = pd.DataFrame({"timestamp": ts, "site": "X", "utilisation":
                       [.2, .95, .96, .97, .3, .91, .2, .92, .93, .2]})
    ev = anomalies.saturation_events(bw, rules)
    assert list(ev["hours"]) == [3, 2]       # the single hour at .91 is not an event
    assert ev["start"].iloc[0] == ts[1]


def test_rolling_robust_z_flags_spike():
    x = pd.Series([10.0, 10.2, 9.8, 10.1, 9.9] * 6 + [20.0])
    z = anomalies.rolling_robust_z(x)
    assert z.iloc[-1] > 10
    assert z.iloc[:-1].abs().max() < 5


def test_forecast_beats_naive_rule(data):
    weekly = forecast.weekly_demand(data["inventory_daily"])
    fc, acc = forecast.forecast_all(weekly, horizon=13)
    assert len(fc) == 13 * len(data["sites"]) * len(data["items"])
    assert (fc["lower95"] <= fc["forecast"]).all() and (fc["forecast"] <= fc["upper95"]).all()
    assert acc["mape_model"].mean() < acc["mape_naive"].mean()


def test_forecast_learns_seasonality():
    weeks = pd.date_range("2021-01-04", periods=156, freq="7D")
    season = 100 + 60 * np.sin(2 * np.pi * weeks.isocalendar().week.to_numpy() / 52.18)
    f = forecast.fit_predict(pd.Series(weeks), pd.Series(season), pd.date_range(
        weeks[-1] + pd.Timedelta(weeks=1), periods=52, freq="7D"))
    assert f["forecast"].max() / f["forecast"].min() > 3   # true ratio: 160 / 40 = 4


def test_inventory_formulas(data, cfg):
    weekly = forecast.weekly_demand(data["inventory_daily"])
    fc, _ = forecast.forecast_all(weekly, horizon=13)
    plan = inventory.plan(data["inventory_daily"], data["purchase_orders"], fc, data["items"],
                          cfg["planning"]["service_level"], cfg["planning"]["review_period_days"])
    assert len(plan) == len(data["sites"]) * len(data["items"])
    assert set(plan["status"]) <= set(inventory.STATUS_ORDER)
    row = plan.iloc[0]
    inv = data["inventory_daily"]
    recent = inv[(inv["date"] > inv["date"].max() - pd.Timedelta(days=84))
                 & (inv["site"] == row["site"]) & (inv["item"] == row["item"])]
    expected_ss = norm.ppf(0.95) * recent["demand"].std() * math.sqrt(row["lead_time_days"])
    assert abs(row["safety_stock"] - expected_ss) <= 1
    assert row["reorder_point"] >= row["safety_stock"]
    assert (plan["suggested_order"] >= 0).all()


def test_pipeline_saves_and_loads(tmp_path):
    db = tmp_path / "supply.sqlite"
    counts = pipeline.run(db, quiet=True)
    assert counts["alerts"] > 0
    t = pipeline.load_tables(db)
    assert t["fuel_daily"]["fuel_loss"].dtype == bool
    assert pd.api.types.is_datetime64_any_dtype(t["alerts"]["time"])
    assert {"critical", "high", "medium", "low"} >= set(t["alerts"]["severity"])
    assert t["costs_monthly"]["cost"].sum() > 0
