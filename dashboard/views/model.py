import altair as alt
import pandas as pd
import streamlit as st
from lib import BLUE, GREEN, INK, ORANGE, banner, footer, query, show

SERIES = {"model": "Our model", "feed": "NTA forecast", "persistence": "No change"}
COLORS = alt.Scale(domain=list(SERIES.values()), range=[BLUE, ORANGE, GREEN])

st.title("Can we trust the predictions?")
banner()
runs = query("select * from ml.model_runs order by run_id desc limit 30")
if runs.empty:
    st.info("No model yet. Training starts on its own once there are at least 3 days of data, "
            "and runs every night at 03:20.")
else:
    run = runs.iloc[0]
    tested = f"{run['test_from']:%d %b}"
    if run["test_to"] != run["test_from"]:
        tested += f" to {run['test_to']:%d %b}"
    st.caption(f"Latest training run: {run['trained_at']:%d %b %Y %H:%M}. Trained on {run['train_from']:%d %b} "
               f"to {run['train_to']:%d %b}, then tested on {tested}, which it had not seen.")
    if not run["promoted"]:
        st.warning(f"The latest model was not put live: it {run['reason']}.")
    a, b, c, d = st.columns(4)
    a.metric("Our average error", f"{run['mae_model_s']:.0f} s")
    b.metric("NTA forecast error", f"{run['mae_feed_s']:.0f} s")
    c.metric("Error if nothing changes", f"{run['mae_persistence_s']:.0f} s",
             help="Assumes the bus stays exactly as late as it is now")
    d.metric("Inside our range", f"{run['interval_coverage']:.0%}", help="The target is 80%")

    left, right = st.columns(2)
    with left:
        st.subheader("Error by how far ahead")
        table = pd.DataFrame(run["by_horizon"])
        long = table.melt(["horizon", "rows"], list(SERIES), "series", "seconds")
        long["horizon"], long["series"] = long["horizon"].astype(int), long["series"].map(SERIES)
        chart = alt.Chart(long).encode(
            x=alt.X("horizon:Q", title="Minutes ahead", axis=alt.Axis(grid=False, values=[5, 10, 20, 30, 45])),
            y=alt.Y("seconds:Q", title="Average error (seconds)"),
            color=alt.Color("series:N", scale=COLORS),
            tooltip=[alt.Tooltip("series:N", title="Forecast"), alt.Tooltip("horizon:Q", title="Minutes ahead"),
                     alt.Tooltip("seconds:Q", title="Average error (s)", format=".0f")])
        show(chart.mark_line(strokeWidth=2) + chart.mark_point(filled=True, size=60), 300)
    with right:
        st.subheader("What the model relies on")
        importance = pd.DataFrame(run["importance"]).head(8)
        base = alt.Chart(importance).encode(y=alt.Y("feature:N", sort=None, title=None, axis=alt.Axis(
            domain=False, ticks=False, labelLimit=220)))
        bars = base.mark_bar(color=BLUE, size=14, cornerRadiusEnd=4).encode(
            x=alt.X("seconds:Q", title="Extra error if this were unknown (seconds)"),
            tooltip=[alt.Tooltip("feature:N", title="Input"), alt.Tooltip("seconds:Q", title="Extra error (s)")])
        show(bars + base.mark_text(align="left", dx=5, color=INK).encode(
            x="seconds:Q", text=alt.Text("seconds:Q", format=".1f")), 300)

    st.subheader("Live predictions, checked after the bus arrived")
    live = query("select * from analytics.mart_prediction_accuracy order by day desc, minutes_ahead")
    if live.empty:
        st.info("This fills in about an hour after the first live predictions.")
    else:
        st.dataframe(live.rename(columns={
            "day": "Day", "minutes_ahead": "Minutes ahead", "predictions": "Predictions",
            "model_mae_s": "Our error (s)", "no_change_mae_s": "No change (s)", "feed_mae_s": "NTA forecast (s)",
            "pct_in_range": "Inside our range %"}), hide_index=True, width="stretch")

st.subheader("Data collection")
health = query("select * from analytics.mart_collection_day order by day desc")
if health.empty:
    st.info("Daily collection figures appear after the first hourly update.")
else:
    st.dataframe(health.rename(columns={
        "day": "Day", "good_polls": "Good polls", "failed_polls": "Failed polls",
        "pct_matched": "Matched to timetable %", "stops_written": "Stop updates",
        "rejected_delays": "Impossible delays ignored"}), hide_index=True, width="stretch")
    st.caption("A full day at the default speed is about 1,300 polls.")
footer()
