import streamlit as st

st.set_page_config(page_title="Dublin bus delays", page_icon=":material/directions_bus:", layout="wide")

st.navigation([
    st.Page("views/live.py", title="Live", icon=":material/near_me:", default=True),
    st.Page("views/my_bus.py", title="My bus", icon=":material/schedule:"),
    st.Page("views/routes.py", title="Routes", icon=":material/route:"),
    st.Page("views/model.py", title="Model and data", icon=":material/monitoring:"),
]).run()
