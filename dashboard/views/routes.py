import altair as alt
import streamlit as st
from lib import BLUE, DAY_TYPES, SEQUENTIAL, banner, footer, need_data, query, show

st.title("Which routes run late?")
banner()
summary = query("select * from analytics.mart_route_summary")
need_data(summary)
days = query("select min(service_date) as first, max(service_date) as last, count(*) as n "
             "from analytics.mart_network_daily")
st.caption(f"{days['n'][0]} days of data, {days['first'][0]:%d %b %Y} to {days['last'][0]:%d %b %Y}. "
           "Late means 6 or more minutes behind the timetable at a stop.")

ranked = summary[summary["enough_data"]].sort_values("pct_late", ascending=False)
if ranked.empty:
    st.info("Routes are ranked once at least 30 trips have been seen on them.")
else:
    count = min(20, len(ranked))
    st.subheader(f"The {count} latest-running routes" if len(ranked) > count else "Routes, latest first")
    top = ranked.head(count)
    base = alt.Chart(top).encode(y=alt.Y("route_key:N", sort=None, title=None,
                                         axis=alt.Axis(domain=False, ticks=False, labelLimit=220)))
    bars = base.mark_bar(color=BLUE, size=14, cornerRadiusEnd=4).encode(
        x=alt.X("pct_late:Q", title="Stops reached 6+ minutes late (%)", axis=alt.Axis(tickCount=5)),
        tooltip=[alt.Tooltip("route_key:N", title="Route"), alt.Tooltip("route_long_name:N", title="Name"),
                 alt.Tooltip("pct_late:Q", title="% late"),
                 alt.Tooltip("median_delay_min:Q", title="Median delay (min)"),
                 alt.Tooltip("p90_delay_min:Q", title="1 in 10 later than (min)"),
                 alt.Tooltip("trips:Q", title="Trips seen")])
    text = base.mark_text(align="left", dx=5, color="#191919").encode(
        x="pct_late:Q", text=alt.Text("pct_late:Q", format=".0f"))
    show(bars + text, 26 * count + 50)

with st.expander("All routes as a table"):
    st.dataframe(summary.sort_values("pct_late", ascending=False)[[
        "operator", "route_short_name", "route_long_name", "trips", "median_delay_min", "p90_delay_min",
        "pct_on_time", "pct_late", "pct_early", "cancelled_trips"]].rename(columns={
            "operator": "Operator", "route_short_name": "Route", "route_long_name": "Name", "trips": "Trips",
            "median_delay_min": "Median delay (min)", "p90_delay_min": "1 in 10 later than (min)",
            "pct_on_time": "On time %", "pct_late": "Late %", "pct_early": "Early %",
            "cancelled_trips": "Cancelled"}), hide_index=True, width="stretch")

st.subheader("When buses run late")
hours = query("select day_type, hour, pct_late, median_delay_min, trips from analytics.mart_network_hour")
hours["days"] = hours["day_type"].map(DAY_TYPES)
order = list(DAY_TYPES.values())
heat = alt.Chart(hours).mark_rect(stroke="#ffffff", strokeWidth=2, cornerRadius=3).encode(
    x=alt.X("hour:O", title="Scheduled hour", axis=alt.Axis(labelAngle=0, domain=False, ticks=False)),
    y=alt.Y("days:N", sort=order, title=None, axis=alt.Axis(domain=False, ticks=False, labelLimit=200,
                                                        labelOverlap=False)),
    color=alt.Color("pct_late:Q", scale=alt.Scale(range=SEQUENTIAL),
                    legend=alt.Legend(title="% late", gradientLength=160)),
    tooltip=[alt.Tooltip("days:N", title="Days"), alt.Tooltip("hour:O", title="Hour"),
             alt.Tooltip("pct_late:Q", title="% late"),
             alt.Tooltip("median_delay_min:Q", title="Median delay (min)"),
             alt.Tooltip("trips:Q", title="Trips seen")])
show(heat, 230)

st.subheader("Day by day")
daily = query("select service_date::text as day, pct_late, trips from analytics.mart_network_daily order by 1")
line = alt.Chart(daily).encode(
    x=alt.X("day:T", title=None, axis=alt.Axis(grid=False, format="%d %b", tickCount=8)),
    y=alt.Y("pct_late:Q", title="Late (%)", scale=alt.Scale(zero=True)),
    tooltip=[alt.Tooltip("day:T", title="Day", format="%a %d %b"), alt.Tooltip("pct_late:Q", title="% late"),
             alt.Tooltip("trips:Q", title="Trips seen")])
show(line.mark_line(color=BLUE, strokeWidth=2) + line.mark_point(color=BLUE, filled=True, size=60), 240)

st.subheader("Stops where buses are latest")
stops = query("""select stop_name, stop_code, median_delay_min, pct_late, trips
                 from analytics.mart_stop_delay where trips >= 30
                 order by median_delay_min desc limit 15""")
st.dataframe(stops.rename(columns={
    "stop_name": "Stop", "stop_code": "Stop number", "median_delay_min": "Median delay (min)",
    "pct_late": "Late %", "trips": "Trips"}), hide_index=True, width="stretch")
footer()
