"""Silence at the start and at the end: pauses within a sentence stay, silence at the end is dropped."""
import numpy as np

from argus_voice.voice import gate_leading_silence, trim_trailing_silence

RATE = 24000


def tone(seconds: float, amp: float = 0.2) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    return (amp * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def silence(seconds: float, amp: float = 0.0005) -> np.ndarray:
    return (amp * np.random.default_rng(0).standard_normal(int(seconds * RATE))).astype(np.float32)


def chunks_of(x: np.ndarray, n: int = 1920):
    for i in range(0, len(x), n):
        yield x[i:i + n]


def test_trailing_silence_is_trimmed():
    x = np.concatenate([tone(0.5), silence(0.64)])
    out = np.concatenate(list(trim_trailing_silence(chunks_of(x), RATE)))
    assert len(out) <= int(0.5 * RATE) + int(0.045 * RATE)
    assert len(out) >= int(0.49 * RATE)
    assert abs(out[-1]) < 1e-3  # faded out, no click


def test_inner_pause_is_kept():
    x = np.concatenate([tone(0.3), silence(0.25), tone(0.3), silence(0.6)])
    out = np.concatenate(list(trim_trailing_silence(chunks_of(x), RATE)))
    expect = int(0.85 * RATE)
    assert abs(len(out) - expect) < int(0.05 * RATE)


def test_long_inner_pause_is_shortened():
    x = np.concatenate([tone(0.3), silence(1.5), tone(0.3)])
    out = np.concatenate(list(trim_trailing_silence(chunks_of(x), RATE)))
    # the silence between the chunks is shortened; in the chunk where sound resumes, at most one chunk (80 ms) stays
    assert len(out) <= int((0.6 + 0.7 + 0.08) * RATE)
    assert len(out) < len(x) - int(0.6 * RATE)


def test_all_silent_yields_almost_nothing():
    out = list(trim_trailing_silence(chunks_of(silence(1.0)), RATE))
    total = sum(len(c) for c in out)
    assert total <= int(0.04 * RATE) + 1


def test_streaming_does_not_delay_loud_audio():
    # the loud part of the first chunk comes out at once, not only after the next chunk
    gen = trim_trailing_silence(iter([tone(0.08), tone(0.08)]), RATE)
    first = next(gen)
    assert len(first) >= int(0.07 * RATE)


def test_gate_then_trim_chain():
    x = np.concatenate([silence(0.3), tone(0.4), silence(0.6)])
    out = np.concatenate(list(trim_trailing_silence(gate_leading_silence(chunks_of(x), RATE), RATE)))
    assert len(out) < int(0.55 * RATE)


def test_clip_problem_flags_sound_after_pause():
    from argus_voice.ack import clip_problem

    rate = 24000
    clean = np.concatenate([tone(0.6), silence(0.1)])
    assert clip_problem(clean, rate, "Ich höre.", "Ich höre.") is None
    babble = np.concatenate([tone(0.6), silence(0.45), tone(0.2)])
    assert clip_problem(babble, rate, "Ich höre.", "Ich höre.") == "sound after pause"
    assert clip_problem(clean, rate, "Ich höre.", "Ich höre. Espier") == "wording"
    comma = np.concatenate([tone(0.4), silence(0.2), tone(0.4)])  # a comma pause stays allowed
    assert clip_problem(comma, rate, "Okay, verstanden.", "Okay, verstanden.") is None


def test_words_close_accepts_known_confusions_only():
    from argus_voice.ack import words_close

    assert words_close("Yeah.", "Ja.")
    assert words_close("Yeah, genau.", "Ja, genau.")
    assert words_close("Again.", "Gern.")  # one word without context: Parakeet guesses
    assert words_close("Ich commit.", "Ich committe.")
    assert not words_close("Ich höre alle.", "Ich höre.")  # appended
    assert not words_close("Ich komme mit.", "Ich committe.")  # word count
    assert not words_close("Gun and Fa.", "Gern.")


def test_max_tokens_leaves_room_but_stops_runaways():
    from argus_voice.voice import max_tokens

    assert max_tokens("Ja.") * 0.08 >= 2.5  # 12.5 tokens per second: a single word may take two and a half seconds
    assert max_tokens("x" * 220) == 472  # the longest sentence the splitter emits: about 38 s at most
    assert max_tokens("x" * 220) < 2048  # far below the model's own limit


def test_acknowledgement_skips_phrases_without_a_checked_take():
    import numpy as np

    from argus_voice.ack import PHRASES, Acknowledger

    ack = Acknowledger.__new__(Acknowledger)  # without the background thread that prepares the cache
    ack.enabled = True
    ack.recent_latency = []
    ack._cycle = {f"en:{k}": __import__("itertools").cycle(v) for k, v in PHRASES["en"].items()}
    clip = np.ones(100, dtype=np.float32)
    ack.clips = {("en", p): clip for p in PHRASES["en"]["question"]}
    ack.clips[("en", "Hm, let me see.")] = np.zeros(0, dtype=np.float32)  # no flawless take in the setup
    said = [ack.choose("How many files are in this folder?", "en") for _ in range(6)]
    assert None not in said
    assert "Hm, let me see." not in said
    ack.clips = {}
    assert ack.choose("How many files are in this folder?", "en") is None  # nothing cached: no acknowledgement
