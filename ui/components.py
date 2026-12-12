"""Shared look and building blocks for the Streamlit screens."""
from __future__ import annotations

import hashlib
import html
import subprocess
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

import config
from agents.schemas import SCORE_FIELDS, Verdict
from core.brand import BrandBrain

PURPLE, PINK, INK = "#5B2D90", "#FF3269", "#1E1530"

SCORE_LABELS = {"visual_generability": "Visuals", "human_independence": "No humans needed",
                "trend_format_match": "Format match", "brand_accuracy": "Brand accuracy",
                "authenticity_ok": "Authentic"}
MOMENTUM = {"rising": ("🔥 Rising", "#E8F7EE", "#13804B"), "peaking": ("⚡ Peaking", "#FFF4DD", "#9A6400"),
            "dying": ("📉 Dying", "#F1F1F4", "#5A5A6E")}
STATUS = {"draft": ("Draft", "#F1F1F4", "#5A5A6E"), "pending_approval": ("Waiting for approval", "#FFF4DD", "#9A6400"),
          "approved": ("Approved", "#E8F7EE", "#13804B"), "rejected": ("Rejected", "#FDECEF", "#B4203F"),
          "produced": ("Produced", "#ECE6F6", PURPLE), "posted": ("Posted", "#E3F0FF", "#1F5FAD"),
          "deferred": ("Deferred", "#F1F1F4", "#5A5A6E")}


def apply_style(brand: BrandBrain) -> None:
    purple = (brand.brand_colors or [PURPLE])[0]
    pink = (brand.brand_colors or [PURPLE, "#fff", PINK])[-1]
    st.markdown(f"""
<style>
  :root {{ --tr-purple: {purple}; --tr-pink: {pink}; }}
  .block-container {{ padding-top: 3.2rem; max-width: 1200px; }}
  .tr-banner {{ position: sticky; top: 0; z-index: 99; background: linear-gradient(90deg, {purple}, {pink});
      color: #fff; padding: .45rem 1rem; border-radius: 10px; font-size: .9rem; margin-bottom: 1rem; }}
  .tr-chip {{ display: inline-block; padding: .12rem .6rem; border-radius: 999px; font-size: .78rem;
      font-weight: 600; margin: 0 .3rem .3rem 0; white-space: nowrap; }}
  .tr-card {{ border: 1px solid #ECE8F3; border-radius: 14px; padding: 1rem 1.1rem; background: #fff;
      box-shadow: 0 1px 2px rgba(30,21,48,.04); height: 100%; }}
  .tr-card h4 {{ margin: .1rem 0 .35rem 0; font-size: 1.05rem; }}
  .tr-muted {{ color: #6B6480; font-size: .88rem; }}
  .tr-feed {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: .82rem; line-height: 1.45;
      background: #FAF8FD; border-radius: 10px; padding: .6rem .8rem; max-height: 420px; overflow-y: auto;
      display: flex; flex-direction: column-reverse; }}  /* keeps the newest line in view */
  .tr-stat {{ border-radius: 12px; padding: .7rem .9rem; background: #FAF8FD; border: 1px solid #ECE8F3; }}
  .tr-stat b {{ font-size: 1.5rem; color: {purple}; display: block; }}
  .stButton > button[kind="primary"] {{ background: {pink}; border-color: {pink}; }}
  section[data-testid="stSidebar"] {{ background: #FAF8FD; }}
</style>""", unsafe_allow_html=True)
    st.markdown(f'<div class="tr-banner">🧪 <b>{html.escape(brand.disclaimer)}</b> · internal concept demo · '
                f'nothing is ever posted automatically</div>', unsafe_allow_html=True)


def chip(text: str, bg: str = "#ECE6F6", fg: str = PURPLE) -> str:
    return f'<span class="tr-chip" style="background:{bg};color:{fg}">{html.escape(text)}</span>'


def status_chip(status: str) -> str:
    label, bg, fg = STATUS.get(status, (status, "#F1F1F4", "#5A5A6E"))
    return chip(label, bg, fg)


def momentum_chip(m: str) -> str:
    label, bg, fg = MOMENTUM.get(m, (m, "#F1F1F4", "#5A5A6E"))
    return chip(label, bg, fg)


def route_chip(route: str, overridden: bool = False) -> str:
    text = "🤖 AI Reel" if route == "ai" else "🎬 Team Shoot"
    if overridden:
        text += " · manual"
    return chip(text, "#ECE6F6" if route == "ai" else "#FFE6EC", PURPLE if route == "ai" else "#B4203F")


def ai_label_chip() -> str:
    return chip("🏷️ AI label required when posting", "#FFF4DD", "#9A6400")


def stat(label: str, value) -> str:
    return f'<div class="tr-stat"><b>{html.escape(str(value))}</b><span class="tr-muted">{html.escape(label)}</span></div>'


def esc(text: str) -> str:
    return html.escape(text or "")


def radar(v: Verdict, height: int = 260) -> go.Figure:
    labels = [SCORE_LABELS[f] for f in SCORE_FIELDS]
    vals = [getattr(v.scores, f) for f in SCORE_FIELDS]
    colour = PURPLE if v.route == "ai" else PINK
    fig = go.Figure(go.Scatterpolar(r=vals + vals[:1], theta=labels + labels[:1], fill="toself",
                                    line=dict(color=colour, width=2), fillcolor=colour + "33",
                                    hovertemplate="%{theta}: %{r}/10<extra></extra>"))
    fig.add_trace(go.Scatterpolar(r=[7] * 6, theta=labels + labels[:1], mode="lines", hoverinfo="skip",
                                  line=dict(color="#B9B2C8", dash="dot", width=1), name="AI bar (avg 7)"))
    fig.update_layout(height=height, margin=dict(l=40, r=40, t=20, b=20), showlegend=False,
                      polar=dict(radialaxis=dict(range=[0, 10], tickvals=[0, 4, 7, 10], tickfont=dict(size=9)),
                                 angularaxis=dict(tickfont=dict(size=11))),
                      paper_bgcolor="rgba(0,0,0,0)")
    return fig


def thumbnail(path: str, kind: str = "image", width: int = 270) -> str | None:
    """A cached JPEG preview of a visual (first frame for videos)."""
    p = Path(path)
    if not p.exists():
        return None
    if kind != "video":
        return str(p)
    out = config.MEDIA_CACHE_DIR / "thumbs" / (hashlib.sha1(str(p).encode()).hexdigest()[:16] + ".jpg")
    if not out.exists():
        out.parent.mkdir(parents=True, exist_ok=True)
        try:
            import imageio_ffmpeg
            subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-loglevel", "error", "-y", "-ss", "0.5", "-i", str(p),
                            "-frames:v", "1", "-vf", f"scale={width}:-2", str(out)], check=True, timeout=30)
        except Exception:  # noqa: BLE001 - a missing preview is cosmetic
            return None
    return str(out)


def _feed_html(job) -> str:
    return '<div class="tr-feed"><div>' + "<br>".join(esc(l) for l in job.lines[-200:]) + "</div></div>"


def live_feed(job) -> None:
    """Show a background job's progress lines. Refreshes itself every second without blocking the page;
    when the job finishes, the whole app reruns once so screens show the new data."""

    @st.fragment(run_every=1.0 if job.running else None)
    def _feed() -> None:
        job.drain()
        if job.running:
            label, state = f"{job.label}… ({job.elapsed / 60:.1f} min)", "running"
        else:
            label = f"{job.label}: {'stopped' if job.error else 'done'} in {job.elapsed / 60:.1f} min"
            state = "error" if job.error else "complete"
        with st.status(label, state=state, expanded=job.running or bool(job.error)):
            st.markdown(_feed_html(job), unsafe_allow_html=True)
        if not job.running and not getattr(job, "_shown_done", False):
            job._shown_done = True
            st.session_state.select_latest = True
            st.rerun(scope="app")

    _feed()


def start_job(job) -> None:
    """Start a background job and tell the user where to watch it."""
    st.session_state.job = job.start()
    st.toast(f"Started: {job.label}. Progress shows at the top of the page.", icon="⏳")


def demo_mode() -> bool:
    return bool(st.session_state.get("demo_cache"))


DEMO_HELP = "Off in Demo Cache Mode (it would call the APIs). Turn Demo Cache Mode off in the sidebar."


def telegram_button(item_type: str, item_id: int, key: str) -> None:
    """Send a reel (video) or brief (PDF) to the allowed Telegram chats with Approve/Reject buttons."""
    from tools import telegram_approvals as tg

    reason = tg.configured()
    if st.button("📨 Send to Telegram", key=key, width="stretch", disabled=bool(reason),
                 help=reason or "Sends it to the approvers in Telegram with Approve / Reject buttons."):
        try:
            with st.spinner("Sending to Telegram…"):
                n = tg.send_item(item_type, item_id)
        except Exception as exc:  # noqa: BLE001 - shown in plain English
            st.error(f"Couldn't send to Telegram: {str(exc).splitlines()[0][:200] if str(exc) else type(exc).__name__}")
        else:
            st.success(f"Sent to {n} Telegram chat(s). Approvals made there show up here.")

