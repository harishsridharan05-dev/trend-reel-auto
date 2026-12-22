

def test_medisim_strategy_language_and_music_reach_the_agents():
    from core.brand import BrandBrain, brand_context
    import json, config
    b = BrandBrain.model_validate(json.loads((config.ROOT / "brands" / "medisimvr.json").read_text()))
    ctx = brand_context(b)
    assert "English only" in ctx and "Content strategy" in ctx and "institutions" in ctx
    assert b.reel_music is False
