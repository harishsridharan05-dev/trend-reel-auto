"""Dead-air trimming for story clips, and the timing/voice/sound text in each shot prompt."""
from agents.story_agent import shot_prompt, story_system_prompt
from tools import speech_trim as st

LINE = "Toss is done, match starts in about ten minutes and we have zero snacks"


def test_whisper_window_cuts_dead_air_with_padding():
    words = [("Toss", 1.94, 2.2), ("snacks.", 5.6, 6.02)]
    w = st.window_from_words(words, "Toss ... snacks", 8.0)
    assert w.method == "whisper"
    assert w.start == round(1.94 - st.LEAD_S, 3)
    assert w.end == round(6.02 + st.TAIL_S, 3)
    assert w.duration < 5.0              # 8 s clip → under 5 s, no long silent hold


def test_last_shot_keeps_reaction_beat():
    words = [("Snacks", 0.0, 0.3), ("go!", 4.5, 4.8)]
    mid = st.window_from_words(words, "Snacks go", 8.0, last=False)
    last = st.window_from_words(words, "Snacks go", 8.0, last=True)
    assert last.end > mid.end and last.end == round(4.8 + st.LAST_TAIL_S, 3)


def test_window_never_too_short_or_outside_clip():
    w = st.window_from_words([("Yes", 7.5, 7.8)], "Yes", 8.0)
    assert w.duration >= st.MIN_SHOT_S - 1e-6 and 0 <= w.start and w.end <= 8.0


def test_mismatched_transcript_is_not_trusted():
    heard = [("crowd", 0.5, 0.9), ("noise", 1.0, 1.4), ("ooh", 2.0, 2.3)]
    assert st.window_from_words(heard, LINE, 8.0) is None
    assert st.window_from_words([], LINE, 8.0) is None


def test_estimate_from_word_count_and_wordless_shot():
    e = st.estimate_window(LINE, 8.0)
    assert e.method == "estimate" and e.start == round(st.EST_START_S - st.LEAD_S, 3) and e.end < 8.0
    full = st.estimate_window("", 8.0)
    assert (full.start, full.end, full.method) == (0.0, 8.0, "full")


def test_clip_window_falls_back_to_estimate_without_audio(tmp_path):
    fake = tmp_path / "no_audio.mp4"
    fake.write_bytes(b"not a video")
    w = st.clip_window(str(fake), LINE, 8.0, last=False, work_dir=tmp_path)
    assert w.method == "estimate"
    assert st.clip_window(str(fake), "", 8.0, last=False, work_dir=tmp_path).method == "full"


def test_shot_prompt_pins_timing_delivery_and_sound():
    p = shot_prompt("Riya, 24, plain blue t-shirt", "living room, evening", "handheld vlog", "sofa",
                    "Riya grabs the empty bowl", "Riya", "We have zero snacks!", delivery="panicked and fast",
                    sound="TV crowd murmur", continues=True, last=True)
    assert "Riya says, panicked and fast, in natural Indian English" in p
    assert "first half second" in p and "big, clear reaction" in p
    assert "TV crowd murmur" in p and "No background music" in p
    assert p.index("Continues directly") < p.index("Action:")
    plain = shot_prompt("c", "s", "st", "", "a", "Riya", "Hi there")
    assert "brief natural reaction" in plain and "Continues directly" not in plain


def test_story_writer_gets_the_playbook():
    sp = story_system_prompt()
    assert "writer-director" in sp and "AI reel playbook" in sp and "dead air" in sp


def test_captions_follow_reworded_ai_dialogue():
    """If the clip says a different line than the script, captions show what is said."""
    from tools.captions import dialogue_words, follow_audio
    lines = ["I am fully ready now.", "Hello there friend."]
    est = dialogue_words(lines, [8.0, 8.0])
    heard = [("I'm", 0.3, 0.5), ("actually", 0.5, 0.9), ("ready", 0.9, 1.2), ("now", 1.2, 1.5),
             ("hello", 8.3, 8.6), ("there", 8.6, 8.9), ("friend", 8.9, 9.3)]
    words = follow_audio(lines, [8.0, 8.0], heard, est)
    first = [w.text for w in words if w.line == 0]
    assert first == ["I'm", "actually", "ready", "now."]          # follows the audio, script spelling where it matches
    assert [w.text for w in words if w.line == 1] == ["Hello", "there", "friend."]
    # a shot where Whisper heard noise keeps the script line
    noisy = follow_audio(lines, [8.0, 8.0], heard[4:], est)
    assert [w.text for w in noisy if w.line == 0] == ["I", "am", "fully", "ready", "now."]
