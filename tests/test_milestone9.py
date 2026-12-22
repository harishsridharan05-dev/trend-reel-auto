"""Milestone 9 tests: brand-safety check, official-weights guard, reviewer restricted-content rule,
Telegram approvals (allow-list, decisions, sending with a fake bot), Demo Cache replay, daily schedule."""
from __future__ import annotations

import argparse
from datetime import date, timedelta
from pathlib import Path

import pytest

import config
import graph
from agents.ai_reel_agent import reel_safety_flags
from agents.schemas import ReviewReport
from agents.team_script_agent import TeamJob, assemble
from core import db
from core.brand import load_brand
from tests.test_graph import _report, _sb, pipeline  # noqa: F401 - fixture reused
from tests.test_team_script import _concept as _team_concept, _copy, _sheet, _verdict
from tools import telegram_approvals as tg
from tools.hf_guard import UnofficialModelRepo, check_repo
from tools.review import decide
from tools.safety import brand_safety_flags
from ui import data

BRAND = load_brand()


# ── brand safety ──────────────────────────────────────────

def _flags(text):
    return brand_safety_flags({"caption": text}, BRAND.no_go_topics, BRAND.dummy_offers)


def test_brand_safety_flags():
    assert _flags("Midnight chips and cold coffee, delivered in about 10 minutes!") == []
    assert _flags("Party starts when the beer arrives") and "alcohol" in _flags("Party starts when the beer arrives")[0]
    assert "competitor" in _flags("Faster than Blinkit, obviously")[0]
    assert "offer not in the demo offers" in _flags("Get 40% off with code PARTY40!")[0]
    assert _flags("DEMO: Free delivery above ₹199") == []                       # an allowed demo offer
    assert "guaranteed" in _flags("Guaranteed at your door")[0]
    assert "politics" in _flags("Election night snacks")[0]
    assert _flags("The beginning of a ginger chai era") == []                    # whole words only ("gin")


def test_reel_and_team_outputs_carry_safety_flags():
    sb = _sb("c01")
    sb = sb.model_copy(update={"hook_text": "Wine night essentials?"})
    assert any(f.startswith("hook: mentions alcohol") for f in reel_safety_flags(sb, BRAND))
    s = assemble(TeamJob(concept=_team_concept(), verdict=_verdict()), _sheet(),
                 _copy(caption="Snack run before the smoke break"), BRAND)
    assert any("tobacco" in f for f in s.safety_flags)


# ── official weights only ─────────────────────────────────

def test_hf_guard_allows_only_official_repos(monkeypatch):
    assert check_repo("hexgrad/Kokoro-82M") == "hexgrad/Kokoro-82M"
    with pytest.raises(UnofficialModelRepo):
        check_repo("someone/Kokoro-82M-reupload")
    from tools import cutout
    monkeypatch.setattr(cutout, "MODEL_REPO", "random/rmbg-copy")
    import huggingface_hub
    monkeypatch.setattr(huggingface_hub, "hf_hub_download", lambda *a, **k: pytest.fail("download attempted"))
    cutout._session.cache_clear()
    with pytest.raises(UnofficialModelRepo):
        cutout._session()


def test_gemini_safety_settings():
    from core.gemini_client import safety_settings
    s = safety_settings()
    assert len(s) == 4 and all(x.threshold.name == "BLOCK_MEDIUM_AND_ABOVE" for x in s)


# ── reviewer: restricted content ──────────────────────────

def test_restricted_content_fails_review_and_old_reports_still_load():
    ok = _report()
    assert decide(ok)[0]
    bad = ok.model_copy(update={"restricted_content_visible": True})
    passed, why = decide(bad)
    assert not passed and "alcohol" in why[0]
    old = ok.model_dump(by_alias=True)
    old.pop("restricted_content_visible")
    assert ReviewReport.model_validate(old).restricted_content_visible is False   # cached reviews from M6-M8


# ── Telegram ──────────────────────────────────────────────

class FakeBot:
    def __init__(self):
        self.sent = []

    async def send_video(self, chat_id, video, caption, reply_markup, **kw):
        self.sent.append(("video", chat_id, caption, reply_markup))

    async def send_document(self, chat_id, document, filename, caption, reply_markup, **kw):
        self.sent.append(("document", chat_id, caption, reply_markup))

    async def send_message(self, chat_id, text, reply_markup=None, **kw):
        self.sent.append(("text", chat_id, text, reply_markup))


@pytest.fixture
def telegram_run(pipeline, monkeypatch, tmp_path):  # noqa: F811
    """A stored run with one pending reel (with a real file) and Telegram 'configured' for chats 111 and 222."""
    pipeline.set_reviews({"c01": [_report()]})
    state = graph.run_pipeline(emit=lambda m: None, client=object(), max_reels=1, notify=False)
    run = data.load_run(state["run_id"])
    reel = run.reels["c01"][-1]
    video = tmp_path / "c01_v1.mp4"
    video.write_bytes(b"\x00" * 1000)
    with db.connect() as conn:
        conn.execute("UPDATE ai_reels SET path = ? WHERE id = ?", (str(video), reel.id))
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "123:FAKE")
    monkeypatch.setattr(config, "TELEGRAM_ALLOWED_CHAT_IDS", {111, 222})
    return run, reel


def test_configured_reasons(monkeypatch):
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", None)
    assert "TELEGRAM_BOT_TOKEN" in tg.configured()
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "x")
    monkeypatch.setattr(config, "TELEGRAM_ALLOWED_CHAT_IDS", set())
    assert "TELEGRAM_ALLOWED_CHAT_IDS" in tg.configured()
    with pytest.raises(tg.TelegramNotConfigured):
        tg.send_text("hi", bot_factory=FakeBot)


def test_pending_and_send_only_to_allowed_chats(telegram_run):
    run, reel = telegram_run
    items = tg.pending_items()
    assert [(i.item_type, i.concept_id) for i in items] == [("ai_reel", "c01")]
    assert "AI label required" in items[0].text
    bot = FakeBot()
    assert tg.send_item("ai_reel", reel.id, bot_factory=lambda: bot) == 2
    assert sorted(c for _, c, _, _ in bot.sent) == [111, 222] and all(k == "video" for k, *_ in bot.sent)
    caption, markup = bot.sent[0][2], bot.sent[0][3]
    assert "Not affiliated" in caption and len(caption) <= tg.CAPTION_LIMIT
    datas = [b.callback_data for row in markup.inline_keyboard for b in row]
    assert datas == [f"ok|ai_reel|{reel.id}", f"no|ai_reel|{reel.id}"]


def test_decisions_respect_allow_list_and_happen_once(telegram_run):
    run, reel = telegram_run
    today = date(2026, 12, 12)
    assert tg.handle_decision(f"ok|ai_reel|{reel.id}", 999, "Mallory", today) == "Not allowed."
    assert data.load_run(run.run_id).reels["c01"][-1].status == "pending_approval"     # unchanged
    assert tg.handle_decision("ok|ai_reel|nope", 111, "Priya", today) == "That button is out of date."
    assert tg.handle_decision("drop|ai_reel|1", 111, "Priya", today) == "That button is out of date."
    msg = tg.handle_decision(f"ok|ai_reel|{reel.id}", 111, "Priya", today)
    assert msg.startswith("✅ Approved") and "Sun 13 Dec" in msg
    last = data.last_decision("ai_reel", reel.id)
    assert last["who"] == "Priya (Telegram)" and last["scheduled_for"] == "2026-12-13"
    assert tg.handle_decision(f"no|ai_reel|{reel.id}", 222, "Arjun", today).startswith("Already decided")
    assert "Concept 1" in tg.week_text(today)                  # scheduled Sun 13 Dec, same week


def test_scan_summary_goes_to_telegram_when_configured(pipeline, monkeypatch):  # noqa: F811
    sent = []
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "123:FAKE")
    monkeypatch.setattr(config, "TELEGRAM_ALLOWED_CHAT_IDS", {111})
    monkeypatch.setattr(tg, "send_text", lambda text, bot_factory=None: sent.append(text) or 1)
    pipeline.set_reviews({"c01": [_report()]})
    state = graph.run_pipeline(emit=lambda m: None, client=object(), max_reels=1)
    assert sent and "waiting for approval" in sent[0]
    assert any("📨 Telegram" in line for line in state["log"])

    monkeypatch.setattr(tg, "send_text", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("network down")))
    pipeline.set_reviews({"c01": [_report()]})
    state = graph.run_pipeline(emit=lambda m: None, client=object(), max_reels=1)
    assert not state.get("failed") and any("not sent" in line for line in state["log"])


def test_bot_builds_with_allow_list(monkeypatch):
    monkeypatch.setattr(config, "TELEGRAM_ALLOWED_CHAT_IDS", {111})
    from bot.telegram_bot import build_app
    app = build_app(token="123456:TESTTOKENabcdefghijklmnopqrstuvwxyz12")
    assert len(app.handlers[0]) == 4 and len(app.handlers[1]) == 1


# ── Demo Cache Mode + schedule ────────────────────────────

def test_replay_cli(pipeline, capsys, monkeypatch, tmp_path):  # noqa: F811
    assert graph.replay_cli(delay=0) == 1                     # nothing to replay yet
    pipeline.set_reviews({"c01": [_report()]})
    graph.run_pipeline(emit=lambda m: None, client=object(), max_reels=1, notify=False)
    assert graph.replay_cli(delay=0) == 0
    out = capsys.readouterr().out
    assert "Demo Cache Mode: replaying run" in out and "📥 Approval queue" in out
    monkeypatch.setattr(graph.settings, "DEMO_CACHE", True)
    monkeypatch.setattr(graph, "run_pipeline", lambda **k: pytest.fail("a live scan ran in Demo Cache Mode"))
    assert graph.main(["--scan"]) == 0


def test_daily_scan_time_parsing():
    from scripts.daily_scan import parse_time
    assert parse_time("09:00") == (9, 0) and parse_time("7:05") == (7, 5)
    for bad in ("25:00", "9am", "09:60"):
        with pytest.raises(argparse.ArgumentTypeError):
            parse_time(bad)


def test_medisim_profile_safety_rules():
    """The MediSim VR profile: its competitors, healthcare no-go topics and approved statistics."""
    import config
    from core.brand import BrandBrain
    from tools.safety import brand_flags, unapproved_stats

    ms = BrandBrain.model_validate_json((config.BRANDS_DIR / "medisimvr.json").read_text(encoding="utf-8"))

    def flags(text):
        return brand_flags({"caption": text}, ms)

    assert flags("92% of students reported increased confidence after VR training") == []
    assert flags("1.5x higher skill retention, 1300+ modules, 15,000+ learners") == []
    assert any("statistic '95%'" in f for f in flags("95% of students passed their viva"))
    assert any("competitor" in f for f in flags("Better than Labster"))
    assert any("replaces" in f for f in flags("VR replaces patients now"))
    assert any("medical advice" in f for f in flags("This home remedy cures fever"))
    assert flags("Practise blood pressure measurement and wound dressing in VR") == []
    assert flags("Blinkit, obviously") == []                     # Zepto's competitors don't apply here
    assert unapproved_stats("92% confident", []) == []            # no key facts → no stats check


def test_product_photo_card_style(tmp_path, monkeypatch):
    """Card style keeps the whole photo (no background removal) in a rounded card."""
    from PIL import Image
    import config
    from tools import products
    monkeypatch.setattr(config, "PRODUCTS_DIR", tmp_path)
    monkeypatch.setattr(config, "MEDIA_CACHE_DIR", tmp_path / "cache")
    Image.new("RGB", (400, 200), (200, 30, 30)).save(tmp_path / "vr-lab.png")
    out = products.product_image("vr-lab", style="card")
    card = Image.open(out)
    assert out.name == "vr-lab.card.png" and card.mode == "RGBA"
    assert card.getpixel((0, 0))[3] == 0                      # rounded corner is transparent
    assert card.getpixel((card.width // 2, card.height // 2))[:3] == (200, 30, 30)
