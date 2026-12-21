

def test_reel_that_feels_like_an_ad_fails_review():
    from agents.schemas import ReviewReport
    from tools.review import decide
    r = ReviewReport(hook_lands_in_2s=True, product_visible=True, captions_readable=True, pacing_ok=True,
                     brand_tone_match=True, third_party_branding_visible=False, visual_quality=9,
                     feels_like_ad=True, issues=[], **{"pass": True})
    ok, reasons = decide(r)
    assert not ok and any("ad" in x for x in reasons)
