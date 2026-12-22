

def test_story_captions_never_cross_a_cut(monkeypatch):
    import numpy as np, soundfile as sf
    from tools import captions
    heard_by_slice = [[("Basically", 0.1, 0.5), ("surgeon", 0.6, 1.0)], [("Wait", 0.0, 0.3), ("which", 0.4, 0.6), ("hand", 0.7, 0.9)]]
    calls = iter(heard_by_slice)
    monkeypatch.setattr(captions, "whisper_words", lambda p: next(calls))
    import tempfile, os
    path = os.path.join(tempfile.mkdtemp(), "a.wav"); sf.write(path, np.zeros(16000 * 3, dtype="float32"), 16000)
    words = captions.whisper_per_shot(path, [1.5, 1.5])
    assert [w for w, s, e in words if s < 1.5] == ["Basically", "surgeon"]
    assert [w for w, s, e in words if s >= 1.5] == ["Wait", "which", "hand"]
