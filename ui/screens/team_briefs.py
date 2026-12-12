"""Screen 4 · Team Shoot Briefs: call sheet, shot list, cast, props, caption copy, PDF, approval."""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

from ui import data
from ui.components import chip, esc, live_feed, status_chip


def approval_box(item_type: str, item_id: int, status: str, key: str) -> None:
    """Approve (with a posting date) or reject. Approved items appear in the Content Calendar."""
    last = data.last_decision(item_type, item_id)
    if last:
        when = last["when"][:16].replace("T", " ")
        extra = f" · scheduled {last['scheduled_for']}" if last.get("scheduled_for") else ""
        st.markdown(f"<span class='tr-muted'>Last decision: <b>{last['decision']}</b> by {esc(last['who'])} "
                    f"on {when}{extra}{' · “' + esc(last['note']) + '”' if last.get('note') else ''}</span>",
                    unsafe_allow_html=True)
    c1, c2, c3, c4 = st.columns([1.1, 1.6, 1, 1])
    day = c1.date_input("Post on", date.today() + timedelta(days=1), key=f"day_{key}")
    note = c2.text_input("Note (optional)", key=f"note_{key}")
    who = st.session_state.get("reviewer_name") or "Reviewer"
    if c3.button("✅ Approve", key=f"ok_{key}", type="primary", width="stretch",
                 disabled=status in ("approved", "produced", "posted")):
        data.decide(item_type, item_id, "approved", who, note, day)
        st.toast("Approved and added to the Content Calendar")
        st.rerun()
    if c4.button("✖️ Reject", key=f"no_{key}", width="stretch", disabled=status == "rejected"):
        data.decide(item_type, item_id, "rejected", who, note)
        st.toast("Rejected")
        st.rerun()


def render(run: data.RunData | None) -> None:
    st.header("🎬 Team Shoot Briefs")
    job = st.session_state.get("job")
    if job and job.running:
        live_feed(job)
    if not run or not run.scripts:
        st.info("No team briefs in this run yet.")
        return
    rows = list(run.scripts.values())
    titles = {r.concept_id: f"{r.script.title} [{r.concept_id}]" + ("  ↩️ fallback" if r.fallback_reason else "")
              for r in rows}
    cid = st.selectbox("Brief", list(titles), format_func=titles.get)
    row = run.scripts[cid]
    s = row.script

    st.markdown(status_chip(row.status) + chip(f"⏱ {s.duration_s}s") + chip(f"📍 {s.location_in_office}")
                + chip(f"🕒 {s.best_post_time}"), unsafe_allow_html=True)
    st.subheader(s.title)
    st.markdown(f"_{esc(s.one_line_pitch)}_")
    if row.fallback_reason:
        st.warning(f"↩️ This was routed to AI first: {row.fallback_reason}")

    st.markdown(f"<div class='tr-card' style='border-color:#FF3269'><b>HOOK · first 2 seconds</b><br>"
                f"{esc(s.hook.first_2s)}<br><span class='tr-muted'>On screen:</span> <b>“{esc(s.hook.on_screen_text)}”</b>"
                f"</div>", unsafe_allow_html=True)
    st.write("")
    left, right = st.columns([2.2, 1])
    with left:
        st.markdown("**🎥 Shot list**")
        st.table(pd.DataFrame([{"Time": sh.timestamp, "Shot": sh.shot, "Who": sh.who, "Action": sh.action,
                                "Dialogue / text": sh.dialogue_or_text} for sh in s.shot_list]).set_index("Time"))
    with right:
        st.markdown("**🎭 Cast**")
        for m in s.cast:
            st.markdown(f"**{esc(m.name)}**: {esc(m.role)}  \n<span class='tr-muted'>{esc(m.why)}</span>",
                        unsafe_allow_html=True)
        st.markdown("**🧺 Props**")
        st.markdown("\n".join(f"- {esc(p)}" for p in s.props))

    st.markdown(f"**🎵 Audio:** {esc(s.audio_suggestion)}")
    st.markdown("**✍️ Caption** (copy button on the right)")
    st.code(s.caption + "\n\n" + " ".join(s.hashtags), language=None, wrap_lines=True)
    st.markdown(f"**📣 CTA:** {esc(s.cta)}" + (f" · **Offer:** `{esc(s.offer)}`" if s.offer else ""))
    with st.expander("🚫 Don't do"):
        st.markdown("\n".join(f"- {esc(d)}" for d in s.dont_do))
    if s.ai_alternative:
        st.info(f"🤖 AI alternative: {s.ai_alternative}")
    for f in s.safety_flags:
        st.error(f"⚠️ Check before posting: {f}")

    c1, c2 = st.columns(2)
    if row.pdf_path and Path(row.pdf_path).exists():
        c1.download_button("📄 Download PDF call sheet", Path(row.pdf_path).read_bytes(),
                           file_name=Path(row.pdf_path).name, mime="application/pdf", width="stretch")
    else:
        c1.button("📄 PDF not available", disabled=True, width="stretch")
    c2.button("📨 Send to Telegram", disabled=True, width="stretch",
              help="Telegram approvals arrive in Milestone 9.")

    st.divider()
    st.markdown("**Approval**")
    approval_box("team_script", row.id, row.status, f"ts{row.id}")
