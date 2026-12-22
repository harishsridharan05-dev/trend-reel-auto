"""Screen 1 · Brand Setup: edit the active brand profile, upload product photos, edit the team roster."""
from __future__ import annotations

import io

import pandas as pd
import streamlit as st
from PIL import Image, UnidentifiedImageError
from pydantic import ValidationError

import config
from core.brand import BrandBrain, TeamMember, save_brand
from tools.products import PHOTO_EXT, product_key
from ui.components import esc

MAX_UPLOAD_MB = 8


def _lines(text: str) -> list[str]:
    return [l.strip() for l in text.splitlines() if l.strip()]


def _real_photo(key: str):
    for ext in PHOTO_EXT:
        p = config.PRODUCTS_DIR / f"{key}{ext}"
        if p.exists():
            return p
    return None


def render(brand: BrandBrain) -> None:
    st.header("🏷️ Brand Setup")
    st.caption(f"Every agent reads this Brand Brain. Saving writes `{config.BRAND_BRAIN_PATH.relative_to(config.ROOT)}`. "
               "Switch brands with `BRAND=<name>` in `.env` (profiles live in `brands/`).")

    with st.form("brand"):
        c1, c2 = st.columns(2)
        company = c1.text_input("Company", brand.company)
        category = c2.text_input("Category", brand.category)
        core = st.text_input("Core promise", brand.core_promise)
        audience = st.text_input("Target audience", brand.target_audience)
        voice = st.text_area("Brand voice", brand.brand_voice, height=70)
        c1, c2 = st.columns(2)
        products = c1.text_area("Products (one per line)", "\n".join(brand.products), height=200)
        usp = c2.text_area("USPs (one per line)", "\n".join(brand.usp), height=90)
        offers = c2.text_area("Offers / CTAs (one per line; the only ones agents may use)",
                              "\n".join(brand.dummy_offers), height=90)
        nogo = st.text_area("No-go topics (one per line)", "\n".join(brand.no_go_topics), height=110)
        platforms = st.text_input("Posting platforms (comma separated)", ", ".join(brand.posting_platforms))
        st.markdown("**Brand colours**")
        cols = st.columns(3)
        defaults = (brand.brand_colors + ["#5B2D90", "#FFFFFF", "#FF3269"])[:3]
        colours = [col.color_picker(name, val) for col, name, val in
                   zip(cols, ("Primary", "Background", "Accent"), defaults)]
        st.markdown("**Team roster** (cast for team shoots)")
        roster = st.data_editor(pd.DataFrame([m.model_dump() for m in brand.team_roster] or [{"name": "", "vibe": ""}]),
                                num_rows="dynamic", width="stretch", key="roster",
                                column_config={"name": "Name", "vibe": "Vibe / strengths"})
        disclaimer = st.text_input("Watermark / disclaimer (shown on every reel)", brand.disclaimer)
        with st.expander("🧠 Company knowledge (facts, rules and ideas every agent follows)"):
            about = st.text_area("About the company", brand.about, height=160)
            c1, c2 = st.columns(2)
            facts = c1.text_area("Key facts: the only statistics content may state (one per line)",
                                 "\n".join(brand.key_facts), height=220)
            rules = c2.text_area("Brand rules (one per line)", "\n".join(brand.brand_rules), height=220)
            pillars = c1.text_area("Content pillars (one per line)", "\n".join(brand.content_pillars), height=130)
            ideas = c2.text_area("Story ideas (one per line)", "\n".join(brand.story_ideas), height=130)
            terms = c1.text_area("Trend search terms (one per line)", "\n".join(brand.trend_search_terms), height=110)
            subs = c2.text_area("Reddit communities (one per line, no r/)", "\n".join(brand.trend_communities), height=110)
            comps = c1.text_area("Competitors (never named in content)", "\n".join(brand.competitors), height=110)
            website = c2.text_input("Website", brand.website)
            style = c2.selectbox("Product photo style", ["cutout", "card"],
                                 index=["cutout", "card"].index(brand.product_photo_style),
                                 help="cutout: background removed (physical products). card: whole photo in a rounded card (software, labs, screens).")
        submitted = st.form_submit_button("💾 Save Brand Brain", type="primary")

    if submitted:
        offers_list = _lines(offers)
        members = [TeamMember(name=str(r["name"]).strip(), vibe=str(r.get("vibe") or "").strip())
                   for r in roster.to_dict("records") if str(r.get("name") or "").strip() not in ("", "None", "nan")]
        try:
            new = brand.model_copy(update={
                "company": company.strip(), "category": category.strip(), "core_promise": core.strip(),
                "target_audience": audience.strip(), "brand_voice": voice.strip(), "products": _lines(products),
                "usp": _lines(usp), "dummy_offers": offers_list, "no_go_topics": _lines(nogo),
                "posting_platforms": [p.strip() for p in platforms.split(",") if p.strip()],
                "brand_colors": colours, "team_roster": members,
                "disclaimer": disclaimer.strip() or brand.disclaimer,
                "about": about.strip(), "key_facts": _lines(facts), "brand_rules": _lines(rules),
                "content_pillars": _lines(pillars), "story_ideas": _lines(ideas),
                "trend_search_terms": _lines(terms), "trend_communities": [c.removeprefix("r/") for c in _lines(subs)],
                "competitors": _lines(comps), "website": website.strip(), "product_photo_style": style})
            BrandBrain.model_validate(new.model_dump())
            if not new.products:
                raise ValueError("Add at least one product.")
            save_brand(new)
        except (ValidationError, ValueError) as exc:
            st.error(f"Not saved: {exc}")
        else:
            st.success("Saved. New scans will use the updated Brand Brain.")
            st.rerun()

    st.divider()
    st.subheader("📦 Product photos")
    st.caption("AI reels place these on screen. With the “cutout” style the background is removed automatically; "
               "with “card” the whole photo is shown in a rounded card. "
               "Until you upload one, a labelled placeholder card is used.")
    cols = st.columns(4)
    for i, name in enumerate(brand.products):
        key = product_key(name)
        real = _real_photo(key)
        placeholder = config.PRODUCTS_DIR / f"{key}.placeholder.png"
        with cols[i % 4]:
            img = real or (placeholder if placeholder.exists() else None)
            if img:
                st.image(str(img), width="stretch")
            st.markdown(f"**{esc(name)}**  \n<span class='tr-muted'>{'✅ real photo' if real else 'placeholder'}</span>",
                        unsafe_allow_html=True)

    with st.form("upload", clear_on_submit=True):
        c1, c2 = st.columns([1, 2])
        which = c1.selectbox("Product", brand.products)
        up = c2.file_uploader("Photo (PNG or JPG, product on a plain background works best)",
                              type=["png", "jpg", "jpeg", "webp"])
        if st.form_submit_button("⬆️ Upload photo") and up is not None:
            if up.size > MAX_UPLOAD_MB * 1024 * 1024:
                st.error(f"That file is over {MAX_UPLOAD_MB} MB. Please use a smaller photo.")
            else:
                try:
                    im = Image.open(io.BytesIO(up.getvalue()))
                    im.load()
                except (UnidentifiedImageError, OSError):
                    st.error("That file isn't a readable image.")
                else:
                    key = product_key(which)
                    for ext in PHOTO_EXT:                       # one photo per product
                        (config.PRODUCTS_DIR / f"{key}{ext}").unlink(missing_ok=True)
                    im.thumbnail((1600, 1600))
                    im.save(config.PRODUCTS_DIR / f"{key}.png")
                    st.success(f"Saved the photo for {which}. It's used from the next reel on.")
                    st.rerun()
