"""Shared queries, chart styling and page furniture."""
import altair as alt
import pandas as pd
import psycopg
import streamlit as st

from busdelay.db import connect

BLUE, ORANGE, GREEN = "#257de0", "#f47230", "#00b894"
INK, MUTED, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
SEQUENTIAL = ["#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]
DAY_TYPES = {"weekday": "Weekdays", "saturday": "Saturdays", "sunday": "Sundays and holidays"}


@st.cache_data(ttl=30, show_spinner=False)
def query(sql, params=None):
    """Run a read-only query. Tables that do not exist yet give an empty frame."""
    try:
        with connect() as conn:
            cur = conn.execute(sql, params)
            return pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])
    except (psycopg.errors.UndefinedTable, psycopg.errors.InvalidSchemaName):
        return pd.DataFrame()


def minutes(seconds):
    """-90 -> '1.5 min early', 200 -> '3.3 min late'."""
    value = seconds / 60
    if abs(value) < 0.5:
        return "on time"
    return f"{abs(value):.0f} min {'late' if value > 0 else 'early'}"


def style(chart, height=300):
    return (chart.properties(height=height)
            .configure_view(stroke=None)
            .configure_axis(labelColor=MUTED, titleColor=MUTED, gridColor=GRID, domainColor=AXIS,
                            tickColor=AXIS, labelFontSize=12, titleFontSize=12, titleFontWeight="normal")
            .configure_legend(labelColor=INK, titleColor=MUTED, labelFontSize=12, orient="top", title=None))


def show(chart, height=300):
    st.altair_chart(style(chart, height), width="stretch")


def hour_axis(**kwargs):
    return alt.X("hour:Q", title="Scheduled hour", scale=alt.Scale(domain=[0, 23]),
                 axis=alt.Axis(grid=False, values=list(range(0, 24, 3)),
                               labelExpr="datum.value + ':00'"), **kwargs)


def route_labels():
    routes = query("select route_key, operator, route_short_name, route_long_name from analytics.dim_route")
    if routes.empty:
        return {}
    routes["order"] = routes["route_short_name"].str.extract(r"(\d+)")[0].astype(float)
    routes = routes.sort_values(["order", "route_short_name"])
    names = routes["route_short_name"].value_counts()
    return {r.route_key: r.route_short_name + (f" - {r.route_long_name}" if r.route_long_name else "")
            + (f" ({r.operator})" if names[r.route_short_name] > 1 else "")
            for r in routes.itertuples()}


def banner():
    """Say plainly when the numbers are simulated or out of date."""
    simulated = not query("select 1 from ops.settings where key = 'simulated'").empty
    if simulated:
        st.warning("**Demo data.** These buses and routes are simulated. Nothing here describes a real "
                   "Dublin bus, and the \"NTA forecast\" is simulated too.", icon=":material/science:")
    last = query("select max(polled_at) as at from raw.polls where ok")
    at = None if last.empty else last["at"][0]
    if at is None or pd.isna(at):
        st.info("No live data has been collected yet. The first poll arrives a few minutes after the "
                "collector starts, once the timetable has loaded.")
        return None
    age = (pd.Timestamp.now(tz="UTC") - at).total_seconds() / 60
    if simulated:
        st.caption(f"The simulation stopped at {at.tz_convert('Europe/Dublin'):%H:%M on %d %b %Y}.")
    elif age > 5:
        st.error(f"Live data is {age:.0f} minutes old. Check the collector: `docker compose logs collector`",
                 icon=":material/schedule:")
    return at


def footer():
    st.divider()
    st.caption("Contains public transport data from the [National Transport Authority]"
               "(https://www.nationaltransport.ie/), licensed under CC BY 4.0. The data is provided "
               "\"as is\"; the NTA is not responsible for errors or inaccuracies. This is an independent "
               "project, not an NTA or Dublin Bus service.")


def need_data(frame, message="This fills in after the first hourly update, once buses have been seen."):
    if frame.empty:
        st.info(message)
        footer()
        st.stop()
