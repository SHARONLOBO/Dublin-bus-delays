import pydeck as pdk
import streamlit as st
from lib import banner, footer, minutes, query, route_labels

BANDS = [("Early", -1e9, -60, "#6a4ce2"), ("On time", -60, 360, "#0aac23"),
         ("6 to 15 min late", 360, 900, "#fbb315"), ("15+ min late", 900, 1e9, "#dc3c3d")]

st.title("Dublin buses right now")
polled_at = banner()


@st.fragment(run_every=60)
def live():
    buses = query("""
        select b.route_key, r.route_short_name as route, b.headsign, b.delay_s, s.stop_name, s.lat, s.lon
        from live.buses b join gtfs.routes r using (route_key)
        join gtfs.stops s on s.stop_id = b.next_stop_id""")
    if buses.empty:
        st.info("No buses are running right now, or none have been seen yet. "
                "Dublin Bus does not run on Christmas Day.")
        return
    labels = route_labels()
    options = [k for k in labels if k in set(buses["route_key"])]
    chosen = st.multiselect("Routes", options, format_func=labels.get, placeholder="All routes")
    if chosen:
        buses = buses[buses["route_key"].isin(chosen)]

    late, early = (buses["delay_s"] >= 360).mean(), (buses["delay_s"] < -60).mean()
    a, b, c, d = st.columns(4)
    a.metric("Buses on the road", f"{len(buses):,}")
    b.metric("On time", f"{1 - late - early:.0%}", help="From 1 minute early up to 6 minutes late")
    c.metric("6 or more minutes late", f"{late:.0%}")
    d.metric("Typical delay", minutes(buses["delay_s"].median()), help="Median across running buses")

    buses["status"] = [minutes(s) for s in buses["delay_s"]]
    buses["band"], buses["color"] = "", None
    for name, low, high, color in BANDS:
        inside = (buses["delay_s"] >= low) & (buses["delay_s"] < high)
        buses.loc[inside, "band"] = name
        rgb = [int(color[i:i + 2], 16) for i in (1, 3, 5)]
        buses["color"] = [rgb if hit else old for hit, old in zip(inside, buses["color"], strict=True)]
    st.html(" &nbsp; ".join(
        f'<span style="display:inline-block;width:10px;height:10px;border-radius:50%;background:{color}">'
        f'</span> {name} ({(buses["band"] == name).sum()})' for name, _, _, color in BANDS))
    st.pydeck_chart(pdk.Deck(
        map_style="light",
        initial_view_state=pdk.ViewState(latitude=53.345, longitude=-6.265, zoom=10.7),
        layers=[pdk.Layer("ScatterplotLayer", buses, get_position=["lon", "lat"], get_fill_color="color",
                          get_radius=60, radius_min_pixels=5, radius_max_pixels=12, stroked=True,
                          get_line_color=[255, 255, 255], line_width_min_pixels=1.5, pickable=True)],
        tooltip={"text": "{route} to {headsign}\n{status}\nNext stop: {stop_name}"}), height=480)
    st.caption("Each dot sits at the bus's next stop, not at its exact GPS position.")

    st.subheader("Furthest behind")
    worst = buses.sort_values("delay_s", ascending=False).head(15)
    st.dataframe(worst[["route", "headsign", "status", "stop_name"]].rename(columns={
        "route": "Route", "headsign": "Towards", "status": "Running", "stop_name": "Next stop"}),
        hide_index=True, width="stretch")


if polled_at is not None:
    live()
footer()
