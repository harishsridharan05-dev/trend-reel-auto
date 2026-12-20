"""Screen 6 · Content Calendar: week view of approved items, AI vs team colour-coded, with status chips."""
from __future__ import annotations

from datetime import date, timedelta

import streamlit as st

from ui import data
from ui.components import PINK, PURPLE, esc, status_chip


def render() -> None:
    st.header("🗓️ Content Calendar")
    st.caption("Approved items, by the posting date chosen at approval. Posting is done by hand; "
               "mark items here once they're shot or posted.")
    today = date.today()
    c1, c2, c3 = st.columns([1, 1, 4])
    offset = st.session_state.get("cal_offset", 0)
    if c1.button("◀ Previous week"):
        st.session_state.cal_offset = offset - 1
        st.rerun()
    if c2.button("Next week ▶"):
        st.session_state.cal_offset = offset + 1
        st.rerun()
    start = today - timedelta(days=today.weekday()) + timedelta(weeks=st.session_state.get("cal_offset", 0))
    c3.markdown(f"<div style='padding-top:.45rem'><b>Week of {start:%d %b %Y}</b> · "
                f"<span style='color:{PURPLE}'>■</span> AI reel &nbsp; <span style='color:{PINK}'>■</span> "
                f"team shoot</div>", unsafe_allow_html=True)

    items = data.calendar_items(start)
    cols = st.columns(7)
    for i, col in enumerate(cols):
        day = start + timedelta(days=i)
        todays = [it for it in items if it.day == day]
        with col:
            is_today = day == today
            st.markdown(f"<div style='text-align:center;padding:.3rem;border-radius:8px;"
                        f"background:{'#ECE6F6' if is_today else '#FAF8FD'}'><b>{day:%a}</b><br>"
                        f"<span class='tr-muted'>{day:%d %b}</span></div>", unsafe_allow_html=True)
            if not todays:
                st.markdown("<div class='tr-muted' style='text-align:center;padding:.8rem 0'>·</div>",
                            unsafe_allow_html=True)
            for it in todays:
                colour = PURPLE if it.kind == "ai" else PINK
                icon = "🤖" if it.kind == "ai" else "🎬"
                st.markdown(f"<div style='border-left:5px solid {colour};background:#fff;border-radius:8px;"
                            f"padding:.45rem .5rem;margin:.4rem 0;box-shadow:0 1px 2px rgba(0,0,0,.06)'>"
                            f"<div style='font-size:.85rem;font-weight:600'>{icon} {esc(it.title)}</div>"
                            f"<div style='margin-top:.25rem'>{status_chip(it.status)}</div>"
                            f"<div class='tr-muted' style='font-size:.75rem'>by {esc(it.who)}</div></div>",
                            unsafe_allow_html=True)
                nxt = "produced" if it.kind == "team" and it.status == "approved" else \
                      "posted" if it.status in ("approved", "produced") else None
                if nxt and st.button("🎬 Mark shot" if nxt == "produced" else "📤 Mark posted",
                                     key=f"mk_{it.item_type}_{it.item_id}", width="stretch"):
                    data.set_item_status(it.item_type, it.item_id, nxt)
                    st.rerun()
    if not items:
        st.info("Nothing approved for this week yet. Approve a reel or a team brief to schedule it.")
