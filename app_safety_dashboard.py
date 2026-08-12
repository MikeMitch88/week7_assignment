import pandas as pd
import plotly.express as px
import streamlit as st

# ---------------------------------------------------------------------------
# DESIGN CHOICES (documentation)
# ---------------------------------------------------------------------------
# 1) We load the CSV through @st.cache_data so the dataset is parsed only once
#    per session (or until the file changes). This keeps the dashboard snappy
#    and avoids re-reading the file on every sidebar interaction.
# 2) Critical incidents are defined as severity >= 4. Severity is an ordinal
#    scale where 5 = highest risk, so >= 4 is a defensible, easy-to-explain
#    threshold that still captures a meaningful slice of the data.
# 3) Plotly is used for charts because it is interactive out of the box and
#    renders inside Streamlit without extra work.
# 4) Every chart reads the *filtered* dataframe that is built after the
#    sidebar controls, so all visuals stay in sync with the filters (req. 5).
# 5) The alert threshold (default 25 critical incidents) is user-adjustable
#    in the sidebar so safety leads can tune the sensitivity themselves.
# ---------------------------------------------------------------------------


@st.cache_data
def load_data():
    """Load and prep the HSE incident dataset once, then cache it."""
    df = pd.read_csv("safety_incidents.csv", parse_dates=["incident_date"])

    # Parse the time column and derive the hour-of-day / day-of-week fields.
    # A clean time index makes the shift x weekday heatmap (req. 4) trivial.
    df["incident_time"] = pd.to_datetime(df["incident_time"], format="%H:%M")
    df["hour"] = df["incident_time"].dt.hour
    df["weekday"] = df["incident_date"].dt.day_name()

    # Derive a critical flag used for KPIs and alerting (see design note 2).
    df["is_critical"] = df["severity"] >= 4
    return df


# ----------------------------- PAGE CONFIG --------------------------------
st.set_page_config(page_title="HSE Safety Dashboard", layout="wide")


# ----------------------------- SIDEBAR CONTROLS ----------------------------
# Req 2: filters for Site, Date Range and Incident Type. Multi-selects are
# used so users can combine sites/types, which is more useful for drilling
# into problem areas like Warehouse B.
with st.sidebar:
    st.header("Filters")
    df_full = load_data()

    sites = sorted(df_full["site"].unique())
    sel_sites = st.multiselect("Site / Location", sites, default=sites)

    types = sorted(df_full["incident_type"].unique())
    sel_types = st.multiselect("Incident Type", types, default=types)

    date_min = df_full["incident_date"].min().date()
    date_max = df_full["incident_date"].max().date()
    start_date, end_date = st.date_input(
        "Date Range",
        value=(date_min, date_max),
        min_value=date_min,
        max_value=date_max,
    )

    st.divider()
    # Req 6: alerting threshold the user can tune.
    crit_threshold = st.slider(
        "Critical alert threshold",
        min_value=5,
        max_value=60,
        value=25,
        step=5,
        help="Raise a warning when critical incidents exceed this count.",
    )

# ----------------------------- APPLY FILTERS --------------------------------
# Build the filtered dataframe ONCE; every KPI and chart below uses it so the
# whole page reacts together to any sidebar change (req 5).
mask = (
    df_full["site"].isin(sel_sites)
    & df_full["incident_type"].isin(sel_types)
    & (df_full["incident_date"].dt.date >= start_date)
    & (df_full["incident_date"].dt.date <= end_date)
)
df = df_full.loc[mask].copy()

# ----------------------------- TITLE & ALERT --------------------------------
st.title("HSE Incident Safety Dashboard")
st.caption("Interactive analysis of incident records across all depots and terminals.")

# Req 6: alerting logic. If the filtered critical count breaches the threshold
# we surface a st.warning. We also show a green info banner when we are below
# threshold so the user always sees the current state.
critical_count = int(df["is_critical"].sum())
if critical_count > crit_threshold:
    st.warning(
        f"⚠️ Alert: {critical_count} critical incidents detected "
        f"(threshold {crit_threshold}). Elevated risk — review controls immediately."
    )
else:
    st.info(
        f"Critical incident count is {critical_count} — within the "
        f"{crit_threshold} alert threshold."
    )

# ----------------------------- KPI METRICS ---------------------------------
# Req 3: three top-level KPIs with conditional coloring. We compute month-over-
# month deltas for the trend coloring (red when the latest month is worse).
df = df.sort_values("incident_date")
latest_month = df["incident_date"].dt.to_period("M").max()
prev_month = latest_month - 1

def _delta(a, b):
    return round(a - b, 1) if b else 0.0

def current_and_prev(field, agg="sum"):
    """Compute current and previous month totals for a field.

    agg is one of 'sum', 'mean' or 'count' and is mapped to the matching
    pandas Series method so the call sites stay readable.
    """
    agg_fn = {"sum": "sum", "mean": "mean", "count": "count"}[agg]
    cur = df.loc[df["incident_date"].dt.to_period("M") == latest_month, field]
    prv = df.loc[df["incident_date"].dt.to_period("M") == prev_month, field]
    result = getattr(cur, agg_fn)()
    prev_value = getattr(prv, agg_fn)() if not prv.empty else 0
    return result, prev_value

total_now, total_prev = current_and_prev("event_id", agg="count")
crit_now, crit_prev = current_and_prev("is_critical", agg="sum")
avg_sev_now, avg_sev_prev = current_and_prev("severity", agg="mean")

# Only the most recent full periods are comparable; if the latest month is
# partial, compute the delta against the same number of days. We keep it simple
# here: color is based on a simple MoM delta, which is a fair, explainable rule.
def kpi_color(delta, higher_is_better=False):
    if delta == 0:
        return "normal"
    bad = delta > 0 if not higher_is_better else delta < 0
    return "inverse" if bad else "normal"  # 'inverse' turns the metric red

c1, c2, c3 = st.columns(3)
with c1:
    st.metric(
        "Total Incidents",
        f"{total_now:,}",
        delta=f"{_delta(total_now, total_prev):+.0f} vs prev month",
        delta_color=kpi_color(_delta(total_now, total_prev)),
        help="Higher is worse, so an increase is shown in red.",
    )
with c2:
    st.metric(
        "Avg Severity",
        f"{avg_sev_now:.2f}",
        delta=f"{_delta(avg_sev_now, avg_sev_prev):+.2f} vs prev month",
        delta_color=kpi_color(_delta(avg_sev_now, avg_sev_prev)),
        help="Average severity score (0-5). An increase is shown in red.",
    )
with c3:
    st.metric(
        "Critical Incidents",
        f"{crit_now:.0f}",
        delta=f"{_delta(crit_now, crit_prev):+.0f} vs prev month",
        delta_color=kpi_color(_delta(crit_now, crit_prev)),
        help="Severity >= 4 in the latest month. An increase is shown in red.",
    )

# ----------------------------- VISUALIZATIONS -------------------------------
# Req 4a: time-series of incident trends (daily counts, with a rolling 7-day
# average to smooth weekday noise and reveal the underlying trend).
st.subheader("Incident Trend Over Time")
trend = df.groupby("incident_date").size().reset_index(name="incidents")
trend = trend.set_index("incident_date").asfreq("D", fill_value=0).reset_index()
trend["7-day avg"] = trend["incidents"].rolling(7, min_periods=1).mean()
fig_trend = px.line(
    trend,
    x="incident_date",
    y=["incidents", "7-day avg"],
    labels={"value": "Incidents", "incident_date": "Date", "variable": ""},
    title="Daily incidents (with 7-day rolling average)",
)
fig_trend.update_layout(legend=dict(orientation="h", yanchor="bottom", y=1.02))

# Req 4b: categorical chart — breakdown of incidents by site (bars).
st.subheader("Incidents by Site")
site_agg = df.groupby("site").size().sort_values(ascending=True).reset_index(name="count")
fig_site = px.bar(
    site_agg,
    x="count",
    y="site",
    orientation="h",
    color="count",
    color_continuous_scale="Reds",
    title="Total incidents per site",
    labels={"count": "Incidents", "site": "Site"},
)

# Req 4c: since we have lat/lon per record we render a map. We also add a
# shift x weekday heatmap below as a secondary insight. The map is scaled by
# the number of incidents at each site so problem locations stand out.
st.subheader("Geographic Overview")
if not df.empty:
    geo = df.groupby(["site", "latitude", "longitude"]).size().reset_index(name="incidents")
    fig_map = px.scatter_map(
        geo,
        lat="latitude",
        lon="longitude",
        size="incidents",
        color="incidents",
        hover_name="site",
        color_continuous_scale="Reds",
        zoom=3,
        map_style="open-street-map",
        height=450,
    )
    fig_map.update_layout(margin=dict(l=0, r=0, t=0, b=0))
    st.plotly_chart(fig_map, width="stretch")

    # Req 4c alt: heatmap of incidents by shift x weekday (useful when a site
    # has no coordinates — here we always have them, so this is a bonus view).
    st.subheader("Incident Heatmap: Shift vs Weekday")
    pivot = df.pivot_table(
        index="shift", columns="weekday", values="event_id", aggfunc="count", fill_value=0
    )
    order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    pivot = pivot.reindex(columns=[d for d in order if d in pivot.columns])
    fig_heat = px.imshow(
        pivot,
        text_auto=True,
        color_continuous_scale="Reds",
        labels=dict(x="Weekday", y="Shift", color="Incidents"),
        title="Incidents by shift and weekday",
    )
    st.plotly_chart(fig_heat, width='stretch')
else:
    st.info("No location data in the current filter selection.")

# Show the two main charts in a responsive two-column layout.
col_trend, col_site = st.columns([1.4, 1])
with col_trend:
    st.plotly_chart(fig_trend, width='stretch')
with col_site:
    st.plotly_chart(fig_site, width='stretch')

# ----------------------------- DATA TABLE & EXPORT --------------------------
# Req 7: a download button for the filtered data as CSV. We also show the
# filtered records in an expandable table so users can inspect the raw rows.
st.subheader("Filtered Records")
export_cols = [
    "event_id", "incident_date", "incident_time", "site", "department",
    "shift", "incident_type", "injury_outcome", "severity", "risk_score",
    "potential_sif", "is_critical",
]
export_df = df[export_cols].copy()
csv_data = export_df.to_csv(index=False).encode("utf-8")

st.download_button(
    label="⬇️ Download filtered data (CSV)",
    data=csv_data,
    file_name="hse_filtered_incidents.csv",
    mime="text/csv",
)

with st.expander("View filtered incident table"):
    st.dataframe(export_df, width='stretch', hide_index=True)
