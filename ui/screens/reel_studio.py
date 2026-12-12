"""Screen 5 · AI Reel Studio: storyboard, step tracker, 9:16 player, self-review report, regenerate, approve."""
from __future__ import annotations

from pathlib import Path

import streamlit as st

from tools.review import decide
from ui import actions, data
from ui.components import DEMO_HELP, demo_mode, telegram_button, start_job, ai_label_chip, chip, esc, live_feed, status_chip, thumbnail
from ui.jobs import Job
from ui.screens.team_briefs import approval_box

STEPS = ["Storyboard", "Visuals", "Voiceover", "Captions", "Assembly", "Self-review"]


def _tracker(row: data.ReelRow | None) -> str:
    out = []
    for i, step in enumerate(STEPS):
        if row is None:
            out.append(chip(f"○ {step}", "#F1F1F4", "#8A849A"))
        elif step == "Self-review":
            if row.review is None:
                out.append(chip("⏭ Self-review skipped" if row.review_note else "○ Self-review", "#F1F1F4", "#5A5A6E"))
            else:
                ok, _ = decide(row.review)
                out.append(chip(f"{'✅' if ok else '❌'} Self-review", "#E8F7EE" if ok else "#FDECEF",
                                "#13804B" if ok else "#B4203F"))
        else:
            out.append(chip(f"✓ {step}", "#ECE6F6", "#5B2D90"))
        if i < len(STEPS) - 1:
            out.append("<span class='tr-muted'>→ </span>")
    return "".join(out)


def _review(row: data.ReelRow) -> None:
    r = row.review
    if r is None:
        st.info("Not self-reviewed: " + ("; ".join(row.review_note) or "review skipped"))
        return
    ok, reasons = decide(r)
    (st.success if ok else st.error)(("✅ Passed self-review" if ok else "❌ Failed self-review: " + "; ".join(reasons))
                                     + f" · quality {r.visual_quality}/10")
    checks = {"Hook lands in 2s": r.hook_lands_in_2s, "Product visible": r.product_visible,
              "Captions readable": r.captions_readable, "Pacing": r.pacing_ok, "Brand tone": r.brand_tone_match,
              "No other brands' logos": not r.third_party_branding_visible}
    st.markdown("".join(chip(("✓ " if v else "✗ ") + k, "#E8F7EE" if v else "#FDECEF",
                             "#13804B" if v else "#B4203F") for k, v in checks.items()), unsafe_allow_html=True)
    if r.summary:
        st.markdown(f"_“{esc(r.summary)}”_")
    for i in r.issues:
        where = "hook" if i.scene_no == 0 else "end card" if i.scene_no == 99 else f"scene {i.scene_no}"
        st.markdown(f"- **{where}:** {esc(i.problem)} → _{esc(i.fix)}_")


def render(run: data.RunData | None) -> None:
    st.header("🎞️ AI Reel Studio")
    job = st.session_state.get("job")
    busy = bool(job and job.running)
    if job and job.running:
        live_feed(job)
    if not run:
        st.info("No run yet.")
        return
    ai_ids = [c.concept_id for c in run.concepts if c.concept_id in run.reels
              or (run.verdicts.get(c.concept_id) and run.verdicts[c.concept_id].route == "ai"
                  and not run.verdicts[c.concept_id].rejected)]
    ai_ids.sort(key=lambda cid: cid not in run.reels)          # rendered reels first
    if not ai_ids:
        st.info("No AI-routed concepts in this run.")
        return

    def label(cid: str) -> str:
        c = run.concept(cid)
        tag = "" if cid in run.reels else "  · ⏸️ not rendered"
        return f"{c.title} [{cid}]{tag}"

    cid = st.selectbox("Concept", ai_ids, format_func=label)
    concept = run.concept(cid)
    versions = run.reels.get(cid, [])
    if not versions:
        st.markdown(_tracker(None), unsafe_allow_html=True)
        st.write("")
        st.info("This concept hasn't been rendered yet (it was deferred to keep the scan under ~10 minutes, "
                "or routed to AI by hand).")
        if st.button("🎞️ Render this reel now (about 2–5 min)", type="primary", disabled=busy or demo_mode(),
                     help=DEMO_HELP if demo_mode() else None):
            start_job(Job(f"🎞️ Producing '{concept.title}'",
                                       lambda emit: actions.produce_ai_reel(emit, run.run_id, cid)))
            st.rerun()
        return

    latest = next((v for v in reversed(versions) if v.status in ("pending_approval", "approved", "produced",
                                                                  "posted")), versions[-1])
    vlabels = {v.id: f"v{v.version} · {data.STATUS_LABEL.get(v.status, v.status)}" for v in versions}
    rid = st.radio("Version", [v.id for v in versions], index=[v.id for v in versions].index(latest.id),
                   format_func=vlabels.get, horizontal=True)
    row = next(v for v in versions if v.id == rid)
    res = row.result

    st.markdown(_tracker(row), unsafe_allow_html=True)
    st.write("")
    left, right = st.columns([1, 1.5])
    with left:
        st.markdown(status_chip(row.status) + ai_label_chip(), unsafe_allow_html=True)
        if Path(row.path).exists():
            st.video(row.path)
            st.download_button("⬇️ Download MP4", Path(row.path).read_bytes(), file_name=Path(row.path).name,
                               mime="video/mp4", width="stretch")
        else:
            st.warning("The video file isn't on this computer any more.")
        st.markdown(f"<span class='tr-muted'>{res.duration_s:.1f}s · voice: {esc(res.voice_provider)} · "
                    f"music mood: {esc(res.storyboard.music_mood)}</span>", unsafe_allow_html=True)
        for w in res.warnings:
            st.caption(f"⚠️ {w}")
        telegram_button("ai_reel", row.id, f"tg_ar{row.id}")
    with right:
        st.subheader(concept.title)
        st.markdown(f"**Hook (first 2s):** “{esc(res.storyboard.hook_text)}”  \n"
                    f"**End card CTA:** {esc(res.storyboard.end_card_cta)}")
        for f in res.safety_flags:
            st.error(f"⚠️ Check before posting: {f}")
        st.markdown("**🔍 Self-review report**")
        _review(row)
        st.markdown("**Approval**")
        approval_box("ai_reel", row.id, row.status, f"ar{row.id}")

    st.divider()
    st.markdown("**🖼️ Storyboard**")
    visuals = {v.scene_no: v for v in res.visuals}
    scenes = res.storyboard.scenes
    cols = st.columns(len(scenes))
    for col, s in zip(cols, scenes):
        v = visuals.get(s.scene_no)
        with col:
            thumb = thumbnail(v.path, v.kind) if v else None
            if thumb:
                st.image(thumb, width="stretch")
            st.markdown(f"**Scene {s.scene_no}** · {s.duration_s:.1f}s  \n"
                        f"<span class='tr-muted'>{esc(v.source if v else '?')} {esc(v.kind if v else '')} · "
                        f"{esc(s.camera_motion.replace('_', ' '))}</span>", unsafe_allow_html=True)
            st.markdown(f"🎙️ “{esc(s.voiceover_line)}”")
            if s.on_screen_text:
                st.markdown(f"🔤 **{esc(s.on_screen_text)}**")
            with st.popover("Prompt & regenerate", width="stretch"):
                st.caption("Image prompt")
                st.write(s.image_prompt)
                st.caption(f"Stock keywords: {s.stock_keywords}")
                kw = st.text_input("New search words (optional)", key=f"kw_{row.id}_{s.scene_no}",
                                   placeholder=s.stock_keywords)
                if st.button("🔁 Regenerate scene", key=f"rg_{row.id}_{s.scene_no}", disabled=busy or demo_mode(),
                             width="stretch"):
                    start_job(Job(
                        f"🔁 Regenerating scene {s.scene_no}",
                        lambda emit, n=s.scene_no, k=kw: actions.regenerate_scene(emit, run.run_id, row.id, n, k)))
                    st.rerun()
