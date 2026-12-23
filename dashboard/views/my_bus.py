import altair as alt
import pandas as pd
import streamlit as st
from lib import BLUE, DAY_TYPES, banner, footer, hour_axis, minutes, need_data, query, route_labels, show

st.title("When will my bus come?")
banner()
labels = route_labels()
need_data(pd.DataFrame({"r": list(labels)}))

a, b, c = st.columns(3)
route = a.selectbox("Route", list(labels), format_func=labels.get)
directions = query("""select direction_id, min(headsign) as headsign from (
                        select direction_id, headsign, count(*) as n,
                               rank() over (partition by direction_id order by count(*) desc) as place
                        from gtfs.trips where route_key = %s group by 1, 2) x
                      where place = 1 group by 1 order by 1""", (route,))
if directions.empty:
    st.info("This route is not in the current timetable.")
    footer()
    st.stop()
towards = dict(zip(directions["direction_id"], directions["headsign"], strict=True))
direction = b.selectbox("Towards", list(towards), format_func=lambda d: towards[d] or f"Direction {d}")
stops = query("""select st.stop_id, s.stop_name, s.stop_code, min(st.stop_sequence) as place
                 from gtfs.stop_times st join gtfs.stops s using (stop_id)
                 where st.trip_id in (select trip_id from gtfs.trips
                                      where route_key = %s and direction_id = %s
                                      order by n_stops desc limit 20)
                 group by 1, 2, 3 order by place""", (route, int(direction)))
names = {s.stop_id: s.stop_name + (f" (stop {s.stop_code})" if s.stop_code else "")
         for s in stops.itertuples()}
stop = c.selectbox("Stop", list(names), format_func=names.get, index=len(names) // 2 if names else None)

st.subheader("Buses on their way")
coming = query("""
    select a.target_scheduled_at, a.current_delay_s, a.feed_delay_s,
           a.target_sequence - a.current_sequence as stops_away, p.p10_s, p.p50_s, p.p90_s
    from live.arrivals a
    left join ml.live_predictions p using (trip_id, service_date, target_sequence)
    where a.route_key = %s and a.direction_id = %s and a.target_stop_id = %s
    order by a.target_scheduled_at""", (route, int(direction), stop))
if coming.empty:
    st.info("No bus already on the road is due at this stop in the next hour.")
else:
    local = coming["target_scheduled_at"].dt.tz_convert("Europe/Dublin")

    def clock(seconds):
        return (local + pd.to_timedelta(seconds.astype(float), unit="s")).dt.strftime("%H:%M")

    table = pd.DataFrame({
        "Timetable": local.dt.strftime("%H:%M"),
        "Our prediction": clock(coming["p50_s"]).fillna("-"),
        "Likely between": (clock(coming["p10_s"]) + " and " + clock(coming["p90_s"])).fillna("-"),
        "NTA forecast": clock(coming["feed_delay_s"]),
        "Running now": [minutes(s) for s in coming["current_delay_s"]],
        "Stops away": coming["stops_away"]})
    st.dataframe(table, hide_index=True, width="stretch")
    if coming["p50_s"].isna().all():
        st.caption("Our predictions appear once the model has been trained and scored.")
    else:
        st.caption("\"Likely between\" is meant to contain the real arrival about 8 times out of 10. "
                   "Only buses that have already left their first stop are listed.")

st.subheader("How late this route usually runs")
day_type = st.segmented_control("Days", list(DAY_TYPES), format_func=DAY_TYPES.get, default="weekday")
typical = query("""select hour, median_delay_min, p90_delay_min, pct_late, trips
                   from analytics.mart_route_hour
                   where route_key = %s and direction_id = %s and day_type = %s order by hour""",
                (route, int(direction), day_type or "weekday"))
need_data(typical, "No history for this route on these days yet.")
bars = alt.Chart(typical).mark_bar(color=BLUE, size=16, cornerRadiusEnd=4).encode(
    x=hour_axis(), y=alt.Y("median_delay_min:Q", title="Median delay (minutes)"),
    tooltip=[alt.Tooltip("hour:Q", title="Hour"),
             alt.Tooltip("median_delay_min:Q", title="Median delay (min)"),
             alt.Tooltip("p90_delay_min:Q", title="1 in 10 later than (min)"),
             alt.Tooltip("pct_late:Q", title="% late"), alt.Tooltip("trips:Q", title="Trips seen")])
show(bars, 260)
footer()
