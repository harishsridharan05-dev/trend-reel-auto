"""Screen 3 · Concepts & Routing: pitch, radar chart of judge scores, route badge, reason, tip, overrides."""
from __future__ import annotations

import streamlit as st

from agents.feasibility_judge import AI_MIN_AVERAGE, AI_MIN_SCORE
from ui import actions, data
from ui.components import DEMO_HELP, demo_mode, start_job, chip, esc, live_feed, radar, route_chip, status_chip
from ui.jobs import Job


def render(run: data.RunData | None) -> None:
    st.header("💡 Concepts & Routing")
    if not run or not run.concepts:
        st.info("No concepts yet. Run a scan on the Trend Radar.")
        return
    st.caption(f"Routing rule, enforced in code: 🤖 AI reel only if the average score is ≥ {AI_MIN_AVERAGE:g} "
               f"and every score is ≥ {AI_MIN_SCORE}. Otherwise 🎬 the team shoots it.")
    job = st.session_state.get("job")
    busy = bool(job and job.running)
    demo = demo_mode()
    if job and job.running:
        live_feed(job)

    filt = st.radio("Show", ["All", "🤖 AI", "🎬 Team"], horizontal=True, label_visibility="collapsed")
    for c in run.concepts:
        v = run.verdicts.get(c.concept_id)
        if not v or (filt == "🤖 AI" and v.route != "ai") or (filt == "🎬 Team" and v.route != "human"):
            continue
        trend = run.trend(c.trend_id)
        status = run.concept_status.get(c.concept_id, "draft")
        with st.container(border=True):
            left, right = st.columns([1.6, 1])
            with left:
                badges = route_chip(v.route, v.overridden) + status_chip(status)
                if v.rejected:
                    badges = chip("⛔ Rejected: IP risk", "#FDECEF", "#B4203F") + badges
                st.markdown(f"{badges}<h4 style='margin:.3rem 0'>{esc(c.title)} "
                            f"<span class='tr-muted'>[{c.concept_id}]</span></h4>", unsafe_allow_html=True)
                st.markdown(f"**{esc(c.one_line_pitch)}**")
                if trend:
                    st.markdown(f"<span class='tr-muted'>Trend: {esc(trend.name)}</span>", unsafe_allow_html=True)
                st.markdown(f"🛒 **Product tie-in:** {esc(c.product_tie_in)}")
                with st.expander("Scene outline"):
                    for i, beat in enumerate(c.scene_outline, 1):
                        st.markdown(f"{i}. {esc(beat)}")
                    if c.offer:
                        st.markdown(f"Offer: `{esc(c.offer)}`")
                st.markdown(f"⚖️ **Why:** {esc(v.reason)}")
                if v.blocking_issue and v.blocking_issue.lower() != "none":
                    st.markdown(f"🚧 **Blocking issue:** {esc(v.blocking_issue)}")
                if v.ai_adaptation_tip:
                    st.markdown(f"💡 **AI adaptation tip:** {esc(v.ai_adaptation_tip)}")
                if v.ip_risk:
                    st.markdown(f"©️ **IP note:** {esc(v.ip_note)}")
            with right:
                st.plotly_chart(radar(v), width="stretch", config={"displayModeBar": False},
                                key=f"radar_{c.concept_id}")
                st.markdown(f"<div style='text-align:center' class='tr-muted'>avg <b>{v.average:.1f}</b> · "
                            f"min <b>{v.minimum}</b></div>", unsafe_allow_html=True)
            if v.rejected:
                continue
            b1, b2, b3 = st.columns(3)
            other = "human" if v.route == "ai" else "ai"
            if b1.button("🎬 Send to team instead" if v.route == "ai" else "🤖 Try as AI reel instead",
                         key=f"ov_{c.concept_id}", disabled=busy, width="stretch"):
                data.override_route(run.run_id, c.concept_id, other)
                st.toast(f"{c.title}: route changed to {'AI reel' if other == 'ai' else 'team shoot'}")
                st.rerun()
            has_reel = c.concept_id in run.reels
            has_script = c.concept_id in run.scripts
            if v.route == "ai" and b2.button("🎞️ Render AI reel" if not has_reel else "🎞️ Render a new reel",
                                             key=f"mk_{c.concept_id}", disabled=busy or demo, width="stretch",
                                             help=DEMO_HELP if demo else None):
                start_job(Job(f"🎞️ Producing '{c.title}'",
                                           lambda emit, cid=c.concept_id: actions.produce_ai_reel(emit, run.run_id, cid)))
                st.rerun()
            if v.route == "human" and b2.button("📝 Write team brief" if not has_script else "📝 Rewrite team brief",
                                                key=f"tb_{c.concept_id}", disabled=busy or demo, width="stretch",
                                                help=DEMO_HELP if demo else None):
                start_job(Job(f"📝 Writing the brief for '{c.title}'",
                                           lambda emit, cid=c.concept_id: actions.team_brief(emit, run.run_id, cid)))
                st.rerun()
            if has_reel:
                b3.markdown("<div class='tr-muted' style='padding-top:.5rem'>🎞️ Reel in the AI Reel Studio</div>",
                            unsafe_allow_html=True)
            elif has_script:
                b3.markdown("<div class='tr-muted' style='padding-top:.5rem'>📝 Brief in Team Shoot Briefs</div>",
                            unsafe_allow_html=True)
