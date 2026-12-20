"""TrendReel Agent · Streamlit UI.

Run:  streamlit run app.py

Six screens: Brand Setup, Trend Radar (live agent feed), Concepts & Routing,
Team Shoot Briefs, AI Reel Studio, Content Calendar. Nothing is ever posted
automatically: approvals only schedule items in the calendar.
"""
from __future__ import annotations

import streamlit as st

import config
from core import db
from core.brand import load_brand
from ui import data
from ui.screens import brand_setup, calendar, concepts, reel_studio, team_briefs, trend_radar

st.set_page_config(page_title="TrendReel Agent", page_icon="🎬", layout="wide")
config.ensure_dirs()
db.init_db()

from ui.components import apply_style  # noqa: E402 - after set_page_config

brand = load_brand()
apply_style(brand)

PAGES = {
    "📡 Trend Radar": "radar",
    "💡 Concepts & Routing": "concepts",
    "🎞️ AI Reel Studio": "studio",
    "🎬 Team Shoot Briefs": "briefs",
    "🗓️ Content Calendar": "calendar",
    "🏷️ Brand Setup": "brand",
}

with st.sidebar:
    st.markdown(f"## 🎬 TrendReel Agent\n<span class='tr-muted'>Concept demo for **{brand.company}**</span>",
                unsafe_allow_html=True)
    page = PAGES[st.radio("Go to", list(PAGES), label_visibility="collapsed", key="page")]
    st.divider()
    demo = st.toggle("🎞️ Demo Cache Mode", value=config.DEMO_CACHE, key="demo_cache",
                     help="Replay the last successful run from the database: no API calls, no quota used. "
                          "Use it when presenting.")
    st.text_input("Your name (for approvals)", key="reviewer_name", placeholder="e.g. Priya, Marketing")

    runs = data.pipeline_runs()
    _job = st.session_state.get("job")
    if st.session_state.get("select_latest") and not (_job and _job.running):
        del st.session_state["select_latest"]
        st.session_state.pop("run_pick", None)          # → newest run selected
    run_id = None
    if runs:
        def _label(r: dict) -> str:
            return f"Run {r['id']} · {r['started_at'][5:16].replace('T', ' ')}" + (" ⚠️" if r["status"] != "success" else "")
        ids = [r["id"] for r in runs]
        default = data.latest_successful_run() if demo else ids[0]
        idx = ids.index(default) if default in ids else 0
        run_id = st.selectbox("Showing run", ids, index=idx, format_func=lambda i: _label(
            next(r for r in runs if r["id"] == i)), key="run_pick")
    job = st.session_state.get("job")
    if job and job.running:
        st.info(f"⏳ {job.label}… ({job.elapsed / 60:.1f} min). The feed is on the screen that started it.")
    st.divider()
    st.caption(f"🧪 {brand.disclaimer}. Every AI reel needs an AI label when posted. Nothing is posted by this app.")

run = data.load_run(run_id) if run_id else None

if page == "radar":
    trend_radar.render(run, demo)
elif page == "concepts":
    concepts.render(run)
elif page == "studio":
    reel_studio.render(run)
elif page == "briefs":
    team_briefs.render(run)
elif page == "calendar":
    calendar.render()
else:
    brand_setup.render(brand)

# A finished job changes the data: when it completes, refresh to show the new run.
if job and not job.running and not getattr(job, "_shown_done", False) and page != "radar":
    job._shown_done = True
    st.session_state.select_latest = True
    st.rerun()
