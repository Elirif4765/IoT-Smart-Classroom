import os
from dotenv import load_dotenv
import streamlit as st
import streamlit.components.v1 as components
import requests
import pandas as pd
import altair as alt
from datetime import timezone, timedelta

#settings and stuff (customizable)
load_dotenv()
DATABASE_URL = os.getenv("DATABASE_URL")

WATTS_PER_ZONE = 20
BASELINE_WATTS = 40
DARK_THRESHOLD = 2800
IST = timezone(timedelta(hours=5, minutes=30))

st.set_page_config(page_title="Smart Classroom", layout="wide")


#data helper functions
def fetch_history():
    try:
        res = requests.get(f"{DATABASE_URL}/classroom/history.json", timeout=5)
        if res.status_code == 200:
            return res.json()
    except Exception:
        pass
    return None


def build_sessions(history_data):
    if not history_data:
        return {}

    rows = sorted(history_data.values(), key=lambda r: r.get("time", 0))

    raw_sessions, current, prev_run = [], [], -1
    for row in rows:
        run_sec = row.get("runSeconds", 0)
        if current and run_sec < prev_run:
            raw_sessions.append(current)
            current = []
        current.append(row)
        prev_run = run_sec
    if current:
        raw_sessions.append(current)

    sessions = {}
    for i, records in enumerate(raw_sessions, start=1):
        df = pd.DataFrame(records)
        df["dt"] = pd.to_datetime(df["time"], unit="ms", utc=True).dt.tz_convert(IST)
        df["Time"] = df["dt"].dt.strftime("%I:%M:%S %p")
        df["Z1"] = df["light1"].map({1: "ON", 0: "OFF"})
        df["Z2"] = df["light2"].map({1: "ON", 0: "OFF"})

        start, end = df["dt"].iloc[0], df["dt"].iloc[-1]
        label = f"Session {i} -- {start.strftime('%d %b %Y')} ({start.strftime('%I:%M %p')} - {end.strftime('%I:%M %p')})"
        sessions[label] = df

    return dict(reversed(list(sessions.items())))


#charts
def zone_chart(df, col, label_col, title, color):
    return (
        alt.Chart(df, title=title)
        .mark_line(interpolate="step-after", strokeWidth=3, color=color, point=True)
        .encode(
            x=alt.X("Time:N", sort=None, title="Time"),
            y=alt.Y(f"{col}:Q", title="State", scale=alt.Scale(domain=[-0.1, 1.15]), axis=alt.Axis(values=[0, 1])),
            tooltip=["Time:N", alt.Tooltip(f"{label_col}:N", title="Light")],
        )
        .properties(height=240)
    )


def sensor_chart(df, col, title, y_min, y_max, color, threshold=None):
    line = (
        alt.Chart(df, title=title)
        .mark_line(strokeWidth=2.5, color=color, point=True)
        .encode(
            x=alt.X("Time:N", sort=None, title="Time"),
            y=alt.Y(f"{col}:Q", title="", scale=alt.Scale(domain=[y_min, y_max])),
            tooltip=["Time:N", f"{col}:Q"],
        )
    )
    if threshold:
        rule = alt.Chart(pd.DataFrame({"y": [threshold]})).mark_rule(color="red", strokeDash=[4, 4]).encode(y="y:Q")
        return (line + rule).properties(height=210)
    return line.properties(height=210)


#live monitor (html stream)
def render_live_panel():
    html = f"""
    <!DOCTYPE html>
    <html>
    <head>
    <style>
        body {{
            font-family: sans-serif;
            margin: 0;
            color: inherit;
        }}
        .box {{
            background: rgba(128, 128, 128, 0.10);
            border: 1px solid rgba(128, 128, 128, 0.30);
            border-radius: 8px;
            padding: 12px 16px;
        }}
        .top-bar {{
            display: flex;
            justify-content: space-between;
            margin-bottom: 14px;
            font-size: 14px;
        }}
        .zones {{
            display: grid;
            grid-template-columns: 1fr 1fr;
            gap: 16px;
            margin-bottom: 14px;
        }}
        .zone {{
            text-align: center;
            padding: 28px 12px;
            border-radius: 8px;
            border: 2px solid rgba(128, 128, 128, 0.35);
            background: rgba(128, 128, 128, 0.08);
        }}
        .zone.lit {{
            background: #FEF3C7;
            border-color: #F59E0B;
            color: #111;
        }}
        .metrics {{
            display: grid;
            grid-template-columns: repeat(5, 1fr);
            gap: 12px;
        }}
        .m-label {{ font-size: 12px; opacity: 0.75; }}
        .m-val {{ font-size: 22px; font-weight: bold; margin-top: 4px; }}
    </style>
    </head>
    <body>

    <div class="box top-bar">
        <div>Status: <strong id="status">Connecting...</strong></div>
        <div>Last Update: <strong id="updated">--</strong></div>
    </div>

    <div class="zones">
        <div class="zone" id="z1">
            <div><strong>ZONE 1</strong></div>
            <h2 id="z1-light">--</h2>
            <div id="z1-pir">PIR: --</div>
        </div>
        <div class="zone" id="z2">
            <div><strong>ZONE 2</strong></div>
            <h2 id="z2-light">--</h2>
            <div id="z2-pir">PIR: --</div>
        </div>
    </div>

    <div class="metrics">
        <div class="box"><div class="m-label">Power Draw</div><div class="m-val" id="power">-- W</div></div>
        <div class="box"><div class="m-label">Baseline</div><div class="m-val">{BASELINE_WATTS} W</div></div>
        <div class="box"><div class="m-label">Temperature</div><div class="m-val" id="temp">-- °C</div></div>
        <div class="box"><div class="m-label">Humidity</div><div class="m-val" id="hum">-- %</div></div>
        <div class="box"><div class="m-label">Light (LDR)</div><div class="m-val" id="ldr">--</div></div>
    </div>

    <script>
        let state = {{}};

        function render() {{
            if (!state.time) return;

            const age = Math.floor((Date.now() - state.time) / 1000);
            const online = age <= 15;
            document.getElementById("updated").textContent = new Date(state.time).toLocaleTimeString("en-IN");

            const status = document.getElementById("status");
            if (!online) {{
                status.textContent = "Offline (" + Math.trunc(age/60) + "m ago)";
                status.style.color = "#DC2626";
                document.getElementById("z1").className = "zone";
                document.getElementById("z2").className = "zone";
                document.getElementById("z1-light").textContent = "OFFLINE";
                document.getElementById("z2-light").textContent = "OFFLINE";
                document.getElementById("z1-pir").textContent = "PIR: --";
                document.getElementById("z2-pir").textContent = "PIR: --";
                document.getElementById("power").textContent = "-- W";
                document.getElementById("temp").textContent = "-- °C";
                document.getElementById("hum").textContent = "-- %";
                document.getElementById("ldr").textContent = "--";
                return;
            }}

            status.textContent = "Online";
            status.style.color = "#16A34A";

            const l1 = state.light1 === 1;
            const l2 = state.light2 === 1;

            document.getElementById("z1").className = l1 ? "zone lit" : "zone";
            document.getElementById("z1-light").textContent = l1 ? "LIGHT ON" : "LIGHT OFF";
            document.getElementById("z1-pir").textContent = state.zone1 === 1 ? "PIR: Motion" : "PIR: Idle";

            document.getElementById("z2").className = l2 ? "zone lit" : "zone";
            document.getElementById("z2-light").textContent = l2 ? "LIGHT ON" : "LIGHT OFF";
            document.getElementById("z2-pir").textContent = state.zone2 === 1 ? "PIR: Motion" : "PIR: Idle";

            document.getElementById("power").textContent = ((l1 + l2) * {WATTS_PER_ZONE}) + " W";
            document.getElementById("temp").textContent = (state.temperature ?? "--") + " °C";
            document.getElementById("hum").textContent = (state.humidity ?? "--") + " %";
            document.getElementById("ldr").textContent = state.lightLevel ?? "--";
        }}

        const stream = new EventSource("{DATABASE_URL}/classroom/live.json");
        stream.addEventListener("put", e => {{
            const msg = JSON.parse(e.data);
            if (msg.path === "/") state = msg.data || {{}};
            else state[msg.path.replace("/", "")] = msg.data;
            render();
        }});
        stream.addEventListener("patch", e => {{
            Object.assign(state, JSON.parse(e.data).data);
            render();
        }});
        setInterval(render, 1000);
    </script>
    </body>
    </html>
    """
    components.html(html, height=380)


#main app
st.title("Smart Classroom Dashboard")
tab_live, tab_history = st.tabs(["Live Classroom", "Session History"])

with tab_live:
    render_live_panel()

with tab_history:
    sessions = build_sessions(fetch_history())

    if not sessions:
        st.info("No sessions recorded yet.")
    else:
        c_sel, c_btn, c_m1, c_m2, c_m3 = st.columns([3.5, 0.8, 1, 1, 1], vertical_alignment="bottom")
        selected = c_sel.selectbox("Session", list(sessions.keys()))
        if c_btn.button("Reload", use_container_width=True):
            st.rerun()

        df = sessions[selected]
        last = df.iloc[-1]
        run_sec = int(last.get("runSeconds", 0))

        c_m1.metric("Duration", f"{run_sec // 60}m {run_sec % 60}s")
        c_m2.metric("Zone 1 ON", f"{int(last.get('light1Seconds', 0))}s")
        c_m3.metric("Zone 2 ON", f"{int(last.get('light2Seconds', 0))}s")

        z1_col, z2_col = st.columns(2)
        z1_col.altair_chart(zone_chart(df, "light1", "Z1", "Zone 1 Light", "#F59E0B"), use_container_width=True)
        z2_col.altair_chart(zone_chart(df, "light2", "Z2", "Zone 2 Light", "#0284C7"), use_container_width=True)

        t_col, h_col, l_col = st.columns(3)
        t_col.altair_chart(sensor_chart(df, "temperature", "Temperature (°C)", 15, 40, "#DC2626"), use_container_width=True)
        h_col.altair_chart(sensor_chart(df, "humidity", "Humidity (%)", 0, 100, "#059669"), use_container_width=True)
        l_col.altair_chart(sensor_chart(df, "lightLevel", "Light (LDR)", 0, 4095, "#7C3AED", DARK_THRESHOLD), use_container_width=True)