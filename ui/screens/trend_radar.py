"""Screen 2 · Trend Radar: scan button, live agent feed, trend cards, rejected trends."""
from __future__ import annotations

import streamlit as st

import config
from ui import actions, data
from ui.components import start_job, chip, esc, live_feed, momentum_chip, stat
from ui.jobs import Job


def _start_scan(demo: bool, max_reels: int, review: bool, grounding: bool) -> None:
    if demo:
        rid = data.latest_successful_run()
        job = Job("🎞️ Replaying the last run", lambda emit: actions.replay_run(emit, rid))
    else:
        job = Job("🔍 Scanning trends and producing content",
                  lambda emit: actions.full_scan(emit, max_reels=max_reels, review=review, use_grounding=grounding))
    start_job(job)


def _countdown(hours_left: float) -> str:
    if hours_left <= 0:
        return chip("⌛ stale", "#F1F1F4", "#5A5A6E")
    if hours_left < 24:
        return chip(f"⏳ {hours_left:.0f}h left", "#FDECEF", "#B4203F")
    return chip(f"⏳ {hours_left / 24:.0f}d left", "#ECE6F6", "#5B2D90")


def render(run: data.RunData | None, demo: bool) -> None:
    st.header("📡 Trend Radar")
    job = st.session_state.get("job")
    busy = bool(job and job.running)

    c1, c2 = st.columns([1.3, 2])
    with c1:
        if st.button("🔍 Scan Trends Now", type="primary", width="stretch", disabled=busy):
            _start_scan(demo, st.session_state.get("opt_max_reels", config.MAX_AI_REELS_PER_RUN),
                        st.session_state.get("opt_review", True), st.session_state.get("opt_grounding", True))
            st.rerun()
        if demo:
            st.caption("🎞️ Demo Cache Mode: replays the last successful run. No API calls.")
        else:
            st.caption("Runs every agent live: about 10 minutes with 2 AI reels.")
    with c2:
        with st.expander("Scan options", expanded=False):
            st.slider("AI reels to render this run", 0, 4, config.MAX_AI_REELS_PER_RUN, key="opt_max_reels",
                      help="Each reel takes about 1.5–5 minutes. Extra AI concepts are saved as 'deferred' "
                           "and can be rendered from the AI Reel Studio.")
            st.toggle("Self-review each reel with Gemini", True, key="opt_review")
            st.toggle("Try Google Search grounding", True, key="opt_grounding")

    if job:
        live_feed(job)

    if not run:
        st.info("No scan yet. Press **Scan Trends Now** to find today's trends (about 10 minutes), "
                "or load the included sample run to explore the app right away.")
        if st.button("📦 Load the sample run"):
            from scripts.sample_data import load

            try:
                load()
            except SystemExit as exc:
                st.error(str(exc))
            else:
                st.session_state.select_latest = True
                st.rerun()
        return

    if run.status == "failed":
        errs = "; ".join(run.summary.get("errors", [])[:2]) or "a step could not finish"
        st.warning(f"This run stopped early: {errs}. If the free Gemini quota ran out, turn on "
                   "**Demo Cache Mode** in the sidebar to present the last good run, and scan again tomorrow.")
    s = run.summary
    cols = st.columns(5)
    for col, (label, val) in zip(cols, [("trends found", len(run.trends)), ("concepts", len(run.concepts)),
                                        ("AI reels ready", s.get("ai_reels_ready", 0)),
                                        ("team briefs", s.get("team_scripts", 0)),
                                        ("trends not used", len(run.rejected))]):
        col.markdown(stat(label, val), unsafe_allow_html=True)
    st.caption(f"Run {run.run_id} · {run.started_at[:16].replace('T', ' ')} · "
               f"{'✅ finished' if run.status == 'success' else '⚠️ ' + run.status}")

    rejected_names = {n for n, _ in run.rejected}
    order = {"rising": 0, "peaking": 1, "dying": 2}
    trends = sorted(run.trends, key=lambda t: (t.name in rejected_names, order.get(t.momentum, 3), t.urgency_hours))
    cols = st.columns(3)
    for i, t in enumerate(trends):
        left = data.urgency_left(run.trend_created or run.started_at, t.urgency_hours)
        used = [c.title for c in run.concepts if c.trend_id == t.id]
        with cols[i % 3]:
            st.markdown(
                f'<div class="tr-card"><div>{momentum_chip(t.momentum)}{_countdown(left)}'
                f'{chip(t.platform_origin, "#F1F1F4", "#3D3650")}</div>'
                f'<h4>{esc(t.name)}</h4><div class="tr-muted">{esc(t.description)}</div>'
                f'<div style="margin-top:.5rem;font-size:.86rem"><b>Format:</b> {esc(t.format_or_mechanic)}</div>'
                f'<div style="font-size:.86rem"><b>Audio:</b> {esc(t.audio_hint)}</div>'
                + (f'<div style="font-size:.86rem"><b>Hook:</b> {esc(t.recognisable_hook)}</div>' if t.recognisable_hook else "")
                + "".join(f'<div class="tr-muted" style="font-size:.8rem">“{esc(e)}”</div>' for e in t.evidence[:2])
                + f'<div class="tr-muted" style="margin-top:.4rem">Sources: {esc(", ".join(t.sources))}</div>'
                + (f'<div style="margin-top:.4rem">{chip("💡 " + used[0], "#E8F7EE", "#13804B")}</div>' if used else
                   f'<div style="margin-top:.4rem">{chip("no product fit", "#F1F1F4", "#5A5A6E")}</div>'
                   if t.name in rejected_names else "")
                + "</div>", unsafe_allow_html=True)
            st.write("")

    with st.expander(f"🚫 Rejected trends & why ({len(run.rejected)}): unsafe topics or no natural product fit"):
        if not run.rejected:
            st.write("None this run.")
        for name, reason in run.rejected:
            st.markdown(f"- **{esc(name)}**: {esc(reason)}")
