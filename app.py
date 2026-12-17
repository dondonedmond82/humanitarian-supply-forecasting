"""Supply Chain Monitor: Panel dashboard (requires login).

Start it with:  python -m supplychain.serve
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import holoviews as hv  # noqa: E402
import hvplot.pandas  # noqa: E402,F401
import pandas as pd  # noqa: E402
import panel as pn  # noqa: E402
from tornado.web import decode_signed_value  # noqa: E402

from supplychain import security  # noqa: E402
from supplychain.config import alert_rules  # noqa: E402
from supplychain.pipeline import load_tables, run  # noqa: E402

pn.extension("tabulator", sizing_mode="stretch_width", notifications=True, theme="dark")
pn.config.raw_css.append("""
.bk-panel-models-layout-Column, .card { min-width: 0; }
""")

ACCENT = "#f5a524"
TEAL = "#3fb8af"
RED = "#f2495c"
BLUE = "#5794f2"
MUTED = "#8b95a7"
SEVERITY_COLORS = {"critical": RED, "high": "#ff9830", "medium": "#fade2a", "low": MUTED}
STATUS_COLORS = {"stock-out risk": RED, "reorder now": "#ff9830", "ok": "#73bf69"}
PAGES_BY_ROLE = {
    "admin": ["Overview", "Supply & forecast", "Fuel", "IT & bandwidth", "Resources", "Alerts", "Admin"],
    "logistics": ["Overview", "Supply & forecast", "Fuel", "Resources", "Alerts"],
    "it": ["Overview", "IT & bandwidth", "Resources", "Alerts"],
    "viewer": ["Overview", "Resources", "Alerts"],
}


@pn.cache
def data() -> dict[str, pd.DataFrame]:
    return load_tables()


def current_user() -> dict | None:
    raw = pn.state.cookies.get("user") if pn.state.cookies else None
    if not raw:
        return None
    value = decode_signed_value(security.cookie_secret(), "user", raw, max_age_days=1)
    return security.public_profile(value.decode("utf-8")) if value else None


def table(df: pd.DataFrame, height: int = 360, **kw) -> pn.widgets.Tabulator:
    widths = {"message": "48%"} if "message" in df.columns else {}
    return pn.widgets.Tabulator(df, theme="midnight", disabled=True, show_index=False,
                                layout="fit_columns" if widths else "fit_data_fill",
                                widths=widths, height=height, pagination="local",
                                page_size=kw.pop("page_size", 12), **kw)


def color_cells(colors: dict):
    def style(v):
        c = colors.get(v)
        return f"color: {c}; font-weight: 600" if c else ""
    return style


def number(name: str, value, fmt: str = "{value:,.0f}", color: str = ACCENT) -> pn.indicators.Number:
    return pn.indicators.Number(name=name, value=value, format=fmt, default_color=color,
                                font_size="28pt", title_size="10pt", width=215, height=105,
                                sizing_mode="fixed",
                                styles={"background": "#151b26", "border": "1px solid #232c3b",
                                        "border-radius": "10px", "padding": "6px 14px"})


def card(title: str, *objects, **kw) -> pn.Card:
    return pn.Card(*objects, title=title, collapsible=False, header_background="#151b26",
                   styles={"background": "#111620", "border": "1px solid #232c3b"}, **kw)


# ------------------------------------------------------------------------------ pages

def overview_page(d):
    alerts, plan, fuel, bwd, acc = d["alerts"], d["inventory_plan"], d["fuel_daily"], \
        d["bandwidth_daily"], d["forecast_accuracy"]
    last = alerts["time"].max()
    recent = alerts[alerts["time"] > last - pd.Timedelta(days=30)]
    f90 = fuel[fuel["date"] > fuel["date"].max() - pd.Timedelta(days=90)]
    b30 = bwd[bwd["date"] > bwd["date"].max() - pd.Timedelta(days=30)]
    lost = f90["excess_litres"].sum() + f90.loc[f90["fuel_loss"], "unexplained_loss"].sum()
    numbers = pn.FlexBox(
        number("Urgent alerts (30 days)", int(recent["severity"].isin(["critical", "high"]).sum()), color=RED),
        number("Stock-out risks", int((plan["status"] == "stock-out risk").sum()), color=RED),
        number("Items to reorder", int((plan["status"] == "reorder now").sum()), color="#ff9830"),
        number("Fuel lost or wasted (90 days, L)", lost),
        number("Saturated link hours (30 days)", int(b30["saturated_hours"].sum()), color=BLUE),
        number("Forecast error", acc["mape_model"].mean() * 100, "{value:.0f}%", TEAL),
    )
    by_type = (alerts[alerts["time"] > last - pd.Timedelta(days=90)]
               .groupby(["type", "severity"]).size().reset_index(name="alerts"))
    alert_chart = by_type.hvplot.barh(x="type", y="alerts", color="severity", cmap=SEVERITY_COLORS,
                                      height=320, legend="bottom_right", xlabel="", ylabel="Alerts (90 days)",
                                      title="Alerts in the last 90 days", stacked=False, responsive=True)
    costs = d["costs_monthly"]
    cost_chart = (costs.groupby(["month", "category"])["cost"].sum().div(1e6).reset_index()
                  .hvplot.bar(x="month", y="cost", by="category", stacked=True, height=320,
                              ylabel="Million XAF", xlabel="", rot=60, legend="top_left",
                              color=[ACCENT, BLUE, TEAL], title="Monthly cost by category", responsive=True))
    latest = alerts.head(200)[["time", "severity", "site", "category", "type", "message"]]
    t = table(latest, height=380, page_size=10)
    t.style.map(color_cells(SEVERITY_COLORS), subset=["severity"])
    note = pn.pane.Markdown(
        f"Forecast error is the mean absolute percentage error over the last 12 weeks "
        f"({acc['mape_model'].mean():.0%}), against {acc['mape_naive'].mean():.0%} for a "
        f"'last month's average' rule.", styles={"color": MUTED, "font-size": "12px"})
    return pn.Column(numbers, note,
                     pn.Row(card("Alerts", pn.pane.HoloViews(alert_chart)),
                            card("Resource costs", pn.pane.HoloViews(cost_chart))),
                     card("Latest alerts", t))


def supply_page(d, site_w, item_w):
    weekly, fc, plan, inv = d["weekly_demand"], d["forecasts"], d["inventory_plan"], d["inventory_daily"]
    items = d["items"].set_index("code")

    @pn.depends(site_w, item_w)
    def forecast_chart(site, item):
        s = "Bangui" if site == "All sites" else site
        h = weekly[(weekly["site"] == s) & (weekly["item"] == item)].tail(78)
        f = fc[(fc["site"] == s) & (fc["item"] == item)]
        unit = items.loc[item, "unit"]
        band95 = f.hvplot.area(x="week", y="lower95", y2="upper95", color=TEAL, alpha=0.15,
                               label="95% interval")
        band80 = f.hvplot.area(x="week", y="lower80", y2="upper80", color=TEAL, alpha=0.3,
                               label="80% interval")
        actual = h.hvplot.line(x="week", y="demand", color=ACCENT, line_width=2, label="Demand")
        unmet = h[h["unmet"] > 0].hvplot.scatter(x="week", y="demand", color=RED, size=40,
                                                 label="Stock-out week")
        pred = f.hvplot.line(x="week", y="forecast", color=TEAL, line_width=2.5, line_dash="dashed",
                             label="Forecast")
        return (band95 * band80 * actual * unmet * pred).opts(
            height=340, responsive=True, legend_position="top_left", ylabel=f"Weekly demand ({unit})",
            xlabel="", title=f"{items.loc[item, 'name']} · {s}", show_grid=True)

    @pn.depends(site_w, item_w)
    def stock_chart(site, item):
        s = "Bangui" if site == "All sites" else site
        g = inv[(inv["site"] == s) & (inv["item"] == item)].tail(240)
        p = plan[(plan["site"] == s) & (plan["item"] == item)].iloc[0]
        line = g.hvplot.area(x="date", y="stock_on_hand", color=BLUE, alpha=0.35, line_width=2,
                             label="Stock on hand")
        rop = hv.HLine(p["reorder_point"]).opts(color="#ff9830", line_dash="dashed", line_width=2)
        ss = hv.HLine(p["safety_stock"]).opts(color=RED, line_dash="dotted", line_width=2)
        txt = hv.Text(g["date"].iloc[5], p["reorder_point"], " reorder point").opts(
            color="#ff9830", text_align="left", text_baseline="bottom", text_font_size="9pt")
        txt2 = hv.Text(g["date"].iloc[5], p["safety_stock"], " safety stock").opts(
            color=RED, text_align="left", text_baseline="bottom", text_font_size="9pt")
        return (line * rop * ss * txt * txt2).opts(height=300, responsive=True, xlabel="",
                                                  ylabel=items.loc[item, "unit"],
                                                  title="Stock over the last 8 months", show_grid=True)

    @pn.depends(site_w)
    def plan_table(site):
        p = plan if site == "All sites" else plan[plan["site"] == site]
        cols = ["status", "site", "item_name", "stock_on_hand", "on_order", "avg_daily_forecast",
                "days_of_cover", "lead_time_days", "safety_stock", "reorder_point",
                "suggested_order", "unit", "order_value_xaf", "stockout_date"]
        view = p[cols].rename(columns={"item_name": "item", "avg_daily_forecast": "daily_forecast"})
        view = view.assign(daily_forecast=view["daily_forecast"].round(1),
                           stockout_date=view["stockout_date"].dt.strftime("%d %b %Y").fillna("-"))
        t = table(view, height=420, page_size=12, frozen_columns=["status"])
        t.style.map(color_cells(STATUS_COLORS), subset=["status"])
        return t

    def orders_csv():
        site = site_w.value
        p = plan if site == "All sites" else plan[plan["site"] == site]
        p = p[p["suggested_order"] > 0][["site", "item", "item_name", "suggested_order", "unit",
                                         "order_value_xaf", "status"]]
        buf = io.StringIO()
        p.to_csv(buf, index=False)
        buf.seek(0)
        return buf

    download = pn.widgets.FileDownload(callback=orders_csv, filename="suggested_orders.csv",
                                       label="Download suggested orders (CSV)", button_type="warning",
                                       width=280, sizing_mode="fixed")
    total = plan["order_value_xaf"].sum()
    acc = d["forecast_accuracy"].merge(d["items"][["code", "name"]], left_on="item", right_on="code")
    acc_view = (acc.groupby("name")[["mape_model", "mape_naive"]].mean().mul(100).round(1)
                .reset_index().rename(columns={"name": "item", "mape_model": "model_error_%",
                                               "mape_naive": "last_month_rule_error_%"}))
    so = d["stockout_history"].groupby("month")["stockout_days"].sum().reset_index()
    so_chart = so.hvplot.bar(x="month", y="stockout_days", color=RED, rot=60, height=260, xlabel="",
                             ylabel="Site-item days", title="Days with stock-outs (all sites and items)", responsive=True)
    return pn.Column(
        pn.Row(card("Demand forecast (next 13 weeks)", forecast_chart),
               card("Stock level", stock_chart)),
        card("Inventory and procurement plan", pn.Row(download, pn.pane.Markdown(
            f"Total value of suggested orders (all sites): **{total / 1e6:,.1f} million XAF**. "
            "Safety stock covers a 95% service level over the lead time.",
            styles={"color": MUTED})), plan_table),
        pn.Row(card("Forecast accuracy (last 12 weeks)", table(acc_view, height=260)),
               card("Stock-out history", pn.pane.HoloViews(so_chart))),
    )


def fuel_page(d, site_w):
    fuel = d["fuel_daily"]

    def pick(site):
        return fuel if site == "All sites" else fuel[fuel["site"] == site]

    @pn.depends(site_w)
    def numbers(site):
        f = pick(site)
        f = f[f["date"].dt.year == f["date"].dt.year.max()]
        price = 900
        return pn.FlexBox(
            number("Fuel used this year (L)", f["litres_consumed"].sum(), color=BLUE),
            number("Overconsumption days", int(f["overconsumption"].sum()), color="#ff9830"),
            number("Excess fuel (L)", f["excess_litres"].sum()),
            number("Unexplained losses (L)", f.loc[f["fuel_loss"], "unexplained_loss"].sum(), color=RED),
            number("Cost of excess and losses (XAF)",
                   (f["excess_litres"].sum() + f.loc[f["fuel_loss"], "unexplained_loss"].sum()) * price,
                   color=RED),
        )

    @pn.depends(site_w)
    def consumption(site):
        s = "Bria" if site == "All sites" else site
        f = fuel[(fuel["site"] == s)].tail(365)
        used = f.hvplot.line(x="date", y="litres_consumed", color=BLUE, label="Litres used")
        exp = f.hvplot.line(x="date", y="expected_litres", color=MUTED, line_dash="dashed",
                            label="Expected for the run hours")
        over = f[f["overconsumption"]].hvplot.scatter(x="date", y="litres_consumed", color="#ff9830",
                                                      size=60, label="Overconsumption")
        return (used * exp * over).opts(height=320, responsive=True, legend_position="top_left",
                                        ylabel="Litres per day", xlabel="",
                                        title=f"Generator fuel use · {s}", show_grid=True)

    @pn.depends(site_w)
    def stock(site):
        s = "Bria" if site == "All sites" else site
        f = fuel[(fuel["site"] == s)].tail(365)
        lvl = f.hvplot.area(x="date", y="stock_litres", color=TEAL, alpha=0.3, label="Tank stock")
        loss = f[f["fuel_loss"]].hvplot.scatter(x="date", y="stock_litres", color=RED, size=90,
                                                marker="triangle", label="Unexplained loss")
        dl = f[f["litres_delivered"] > 0].hvplot.scatter(x="date", y="stock_litres", color=ACCENT,
                                                         size=40, label="Delivery")
        return (lvl * dl * loss).opts(height=300, responsive=True, legend_position="top_left",
                                      ylabel="Litres", xlabel="", title=f"Fuel stock · {s}",
                                      show_grid=True)

    @pn.depends(site_w)
    def anomalies(site):
        f = pick(site)
        a = f[f["overconsumption"] | f["fuel_loss"]].copy()
        a["type"] = a["fuel_loss"].map({True: "unexplained loss", False: "overconsumption"})
        a["litres"] = a["excess_litres"].where(~a["fuel_loss"], a["unexplained_loss"]).round(0)
        view = a.sort_values("date", ascending=False)[
            ["date", "site", "type", "litres", "run_hours", "litres_consumed", "litres_per_hour",
             "expected_lph", "lph_robust_z"]].round(2)
        view["date"] = view["date"].dt.strftime("%Y-%m-%d")
        t = table(view, height=380)
        t.style.map(color_cells({"unexplained loss": RED, "overconsumption": "#ff9830"}), subset=["type"])
        return t

    return pn.Column(numbers, pn.Row(card("Consumption", consumption), card("Stock", stock)),
                     card("Fuel anomalies", anomalies))


def it_page(d, site_w, month_w):
    bw, bwd, sat, unusual = d["bandwidth_hourly"], d["bandwidth_daily"], d["saturation_events"], \
        d["unusual_traffic"]

    @pn.depends(site_w, month_w)
    def heatmap(site, month):
        s = "Bria" if site == "All sites" else site
        m = pd.Period(month)
        b = bw[(bw["site"] == s) & (bw["timestamp"].dt.to_period("M") == m)].copy()
        b["day"] = b["timestamp"].dt.day
        b["hour"] = b["timestamp"].dt.hour
        return b.hvplot.heatmap(x="day", y="hour", C="utilisation", cmap="inferno", clim=(0, 1),
                                height=360, responsive=True, colorbar=True, xlabel="Day",
                                ylabel="Hour", title=f"Link utilisation · {s} · {m.to_timestamp():%B %Y}",
                                hover_cols=["utilisation"]).opts(invert_yaxis=True, xrotation=90,
                                                                 fontsize={"xticks": 7})

    @pn.depends(site_w)
    def traffic(site):
        s = "Bria" if site == "All sites" else site
        g = bwd[bwd["site"] == s]
        t = g.hvplot.area(x="date", y="traffic_gb", color=BLUE, alpha=0.35, label="Traffic (GB/day)",
                          responsive=True, height=200)
        h = g.hvplot.area(x="date", y="saturated_hours", color=RED, alpha=0.6, label="Saturated hours",
                          responsive=True, height=170)
        return pn.Column(
            pn.pane.HoloViews(t.opts(height=200, responsive=True, xlabel="", ylabel="GB per day",
                                     title=f"Daily traffic · {s}", show_grid=True)),
            pn.pane.HoloViews(h.opts(height=170, responsive=True, xlabel="", ylabel="Hours",
                                     xaxis=None, title="Hours above the saturation level")))

    @pn.depends(site_w)
    def events(site):
        e = sat if site == "All sites" else sat[sat["site"] == site]
        e = e.sort_values("start", ascending=False).assign(
            start=lambda x: x["start"].dt.strftime("%Y-%m-%d %H:%M"),
            end=lambda x: x["end"].dt.strftime("%H:%M"),
            peak_utilisation=lambda x: (x["peak_utilisation"] * 100).round(0).astype(int).astype(str) + "%")
        return table(e, height=320, page_size=8)

    @pn.depends(site_w)
    def unusual_table(site):
        u = unusual if site == "All sites" else unusual[unusual["site"] == site]
        u = u.sort_values("timestamp", ascending=False).assign(
            timestamp=lambda x: x["timestamp"].dt.strftime("%Y-%m-%d %H:%M"),
            utilisation=lambda x: (x["utilisation"] * 100).round(0),
            usual=lambda x: (x["usual"] * 100).round(0),
            robust_z=lambda x: x["robust_z"].round(1)).rename(
            columns={"utilisation": "utilisation_%", "usual": "usual_%"})
        return table(u, height=320, page_size=8)

    sites = d["sites"][["name", "link", "capacity_mbps", "it_cost_xaf_month"]]
    return pn.Column(
        pn.Row(card("Utilisation heat map", heatmap), card("Traffic", traffic)),
        pn.Row(card("Saturation events", events), card("Unusual traffic", unusual_table)),
        card("Links", table(sites, height=260)),
    )


def resources_page(d):
    c = d["costs_monthly"]
    year = c["month"].dt.year.max()
    cy = c[c["month"].dt.year == year]
    by_site = cy.groupby(["site", "category"])["cost"].sum().div(1e6).reset_index()
    chart = by_site.hvplot.barh(x="site", y="cost", by="category", stacked=True, height=360,
                                xlabel="", ylabel="Million XAF", color=[ACCENT, BLUE, TEAL],
                                legend="bottom_right", title=f"Cost by site and category, {year}", responsive=True)
    by_prog = cy.groupby(["programme", "category"])["cost"].sum().div(1e6).reset_index()
    prog = by_prog.hvplot.bar(x="programme", y="cost", by="category", stacked=True, height=360,
                              xlabel="", ylabel="Million XAF", color=[ACCENT, BLUE, TEAL],
                              legend="top_right", title=f"Cost by programme, {year}", rot=20, responsive=True)
    pivot = cy.pivot_table(index="site", columns="category", values="cost", aggfunc="sum").fillna(0)
    pivot["Total"] = pivot.sum(axis=1)
    pivot["Share of total"] = (pivot["Total"] / pivot["Total"].sum() * 100).round(1).astype(str) + "%"
    pivot = pivot.sort_values("Total", ascending=False).reset_index()
    for col in ["Fuel", "IT & connectivity", "Medical supplies", "Total"]:
        pivot[col] = pivot[col].map(lambda v: f"{v:,.0f}")
    return pn.Column(
        pn.Row(card("By site", pn.pane.HoloViews(chart)), card("By programme", pn.pane.HoloViews(prog))),
        card(f"Annual cost per site in XAF ({year})", table(pivot, height=320)),
        pn.pane.Markdown("Fuel is valued at 900 XAF per litre; medical supplies at unit cost; "
                         "connectivity at the monthly link price. All figures are synthetic.",
                         styles={"color": MUTED, "font-size": "12px"}),
    )


def alerts_page(d):
    a = d["alerts"].copy()
    a["time"] = a["time"].dt.strftime("%Y-%m-%d %H:%M")
    sev = pn.widgets.MultiChoice(name="Severity", options=list(SEVERITY_COLORS), value=list(SEVERITY_COLORS))
    cat = pn.widgets.MultiChoice(name="Category", options=sorted(a["category"].unique()),
                                 value=sorted(a["category"].unique()))
    site = pn.widgets.Select(name="Site", options=["All sites"] + sorted(a["site"].unique()))
    text = pn.widgets.TextInput(name="Search", placeholder="word in the message")

    @pn.depends(sev, cat, site, text)
    def view(sev_v, cat_v, site_v, text_v):
        x = a[a["severity"].isin(sev_v) & a["category"].isin(cat_v)]
        if site_v != "All sites":
            x = x[x["site"] == site_v]
        if text_v:
            x = x[x["message"].str.contains(text_v, case=False, regex=False)]
        t = table(x[["time", "severity", "site", "category", "type", "message"]], height=520, page_size=15)
        t.style.map(color_cells(SEVERITY_COLORS), subset=["severity"])
        return pn.Column(pn.pane.Markdown(f"**{len(x)}** alerts"), t)

    rules = alert_rules()
    thresholds = pn.pane.Markdown(
        "\n".join([
            "| Rule | Threshold |", "|---|---|",
            f"| Fuel overconsumption | litres per run hour > {rules['fuel']['robust_z']} robust SD above the 28-day median |",
            f"| Fuel loss | more than {rules['fuel']['unexplained_loss_litres']} L missing from the tank |",
            f"| Bandwidth saturation | ≥ {rules['bandwidth']['saturation_utilisation']:.0%} for ≥ {rules['bandwidth']['alert_min_hours']} hours |",
            f"| Unusual traffic | > {rules['bandwidth']['unusual_robust_z']} robust SD above the usual level for that hour |",
            f"| Multi-signal anomaly | top {rules['multi_signal']['contamination']:.0%} of site-days (Isolation Forest) |",
            "| Stock-out risk | stock + orders below the forecast demand during the lead time |",
            "| Reorder now | stock + orders below the reorder point |",
        ]))
    return pn.Column(pn.Row(card("Filters", pn.Row(sev, cat), pn.Row(site, text)),
                            card("Alert thresholds (config/alerts.yaml)", thresholds)),
                     card("Alerts", view))


def admin_page(user):
    users = security.load_users()
    u = pd.DataFrame([{"username": k, "name": v["name"], "role": v["role"],
                       "role_label": security.ROLES.get(v["role"]), "created": v.get("created", "")}
                      for k, v in sorted(users.items())])
    log = pd.DataFrame(security.read_audit())
    if not log.empty:
        log_t = table(log, height=420, page_size=15)
        log_t.style.map(color_cells({"login_failed": "#ff9830", "login_locked": RED,
                                     "login_blocked": RED, "login_success": "#73bf69"}),
                        subset=["event"])
    else:
        log_t = pn.pane.Markdown("No events yet.")
    refresh = pn.widgets.Button(name="Run the pipeline again", button_type="warning", width=240,
                                sizing_mode="fixed")

    def do_refresh(_):
        refresh.loading = True
        try:
            run(quiet=True)
            pn.state.clear_caches()
            security.audit("pipeline_run", user["username"])
            pn.state.notifications.success("Pipeline finished. Reload the page to see the new data.", 6000)
        finally:
            refresh.loading = False

    refresh.on_click(do_refresh)
    demo = security.demo_users_unchanged()
    warn = pn.pane.Alert(f"Demo accounts still use their default passwords: {', '.join(demo)}. "
                         "Change them with `python -m supplychain.users passwd <user>`.",
                         alert_type="warning") if demo else pn.Spacer(height=0)
    return pn.Column(warn,
                     pn.Row(card("Users", table(u, height=260),
                                 pn.pane.Markdown("Add or change users with "
                                                  "`python -m supplychain.users`.",
                                                  styles={"color": MUTED})),
                            card("Data", refresh, pn.pane.Markdown(
                                "Simulates the data again, then re-runs anomaly detection, "
                                "forecasts, planning and alerts.", styles={"color": MUTED}))),
                     card("Sign-in audit log", log_t))


# ------------------------------------------------------------------------------ build

def build():
    user = current_user()
    if user is None:  # should not happen behind the auth module
        return pn.pane.HTML("<script>window.location.href='/login'</script>"
                            "<p>Please <a href='/login'>sign in</a>.</p>")
    d = data()
    sites = ["All sites"] + d["sites"]["name"].tolist()
    site_w = pn.widgets.Select(name="Site", options=sites, value="All sites")
    item_w = pn.widgets.Select(name="Item (forecast and stock charts)",
                               options=dict(zip(d["items"]["name"], d["items"]["code"])), value="ACT")
    months = sorted(d["bandwidth_hourly"]["timestamp"].dt.to_period("M").astype(str).unique())
    month_w = pn.widgets.Select(name="Month (heat map)", options=months, value=months[-1])
    pages = PAGES_BY_ROLE.get(user["role"], PAGES_BY_ROLE["viewer"])

    builders = {
        "Overview": lambda: overview_page(d),
        "Supply & forecast": lambda: supply_page(d, site_w, item_w),
        "Fuel": lambda: fuel_page(d, site_w),
        "IT & bandwidth": lambda: it_page(d, site_w, month_w),
        "Resources": lambda: resources_page(d),
        "Alerts": lambda: alerts_page(d),
        "Admin": lambda: admin_page(user),
    }
    tabs = pn.Tabs(*[(p, builders[p]()) for p in pages], dynamic=True, tabs_location="above")

    initials = "".join(w[0] for w in user["name"].split()[:2]).upper()
    profile = pn.pane.HTML(f"""
      <div style="display:flex;gap:12px;align-items:center;padding:12px;border:1px solid #232c3b;
                  border-radius:12px;background:#151b26">
        <div style="width:40px;height:40px;border-radius:50%;display:grid;place-items:center;
                    background:linear-gradient(135deg,{ACCENT},#e0731a);color:#1a1206;font-weight:700">
          {initials}</div>
        <div><div style="font-weight:600">{user['name']}</div>
             <div style="font-size:12px;color:{MUTED}">{user['role_label']} · {user['username']}</div></div>
      </div>""", sizing_mode="stretch_width")
    logout = pn.widgets.Button(name="Sign out", button_type="light", icon="logout")
    logout.js_on_click(code="window.location.href = '/logout'")
    hints = {"Supply & forecast": "site, item", "Fuel": "site", "IT & bandwidth": "site, month"}
    used = ", ".join(f"{p} ({h})" for p, h in hints.items() if p in pages)
    sidebar = [profile, logout, pn.layout.Divider(), pn.pane.Markdown("### Filters"), site_w]
    if "Supply & forecast" in pages:
        sidebar.append(item_w)
    if "IT & bandwidth" in pages:
        sidebar.append(month_w)
    if used:
        sidebar.append(pn.pane.Markdown(f"Filters apply to: {used}.",
                                        styles={"color": MUTED, "font-size": "12px"}))
    last = d["inventory_daily"]["date"].max()
    sidebar += [pn.layout.Divider(), pn.pane.Markdown(
        f"Data up to **{last:%d %B %Y}**. Synthetic data for demonstration: no real MSF, "
        "supplier or patient information.", styles={"color": MUTED, "font-size": "12px"})]

    return pn.template.FastListTemplate(
        title="Supply Chain Monitor · Humanitarian logistics, Central African Republic",
        theme="dark", accent=ACCENT, header_background="#111620",
        sidebar=sidebar, main=[tabs], sidebar_width=290, main_layout=None,
        favicon="assets/favicon.svg",
    )


build().servable(title="Supply Chain Monitor")
