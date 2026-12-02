"""Stille am Anfang und am Ende: Pausen im Satz bleiben, Stille am Ende fällt weg."""
import numpy as np

from agent_voice2.voice import gate_leading_silence, trim_trailing_silence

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
    assert abs(out[-1]) < 1e-3  # ausgeblendet, kein Knacken


def test_inner_pause_is_kept():
    x = np.concatenate([tone(0.3), silence(0.25), tone(0.3), silence(0.6)])
    out = np.concatenate(list(trim_trailing_silence(chunks_of(x), RATE)))
    expect = int(0.85 * RATE)
    assert abs(len(out) - expect) < int(0.05 * RATE)


def test_long_inner_pause_is_shortened():
    x = np.concatenate([tone(0.3), silence(1.5), tone(0.3)])
    out = np.concatenate(list(trim_trailing_silence(chunks_of(x), RATE)))
    # gekürzt wird die Stille zwischen den Stücken; im Stück mit dem neuen Einsatz bleibt höchstens ein Stück (80 ms)
    assert len(out) <= int((0.6 + 0.7 + 0.08) * RATE)
    assert len(out) < len(x) - int(0.6 * RATE)


def test_all_silent_yields_almost_nothing():
    out = list(trim_trailing_silence(chunks_of(silence(1.0)), RATE))
    total = sum(len(c) for c in out)
    assert total <= int(0.04 * RATE) + 1


def test_streaming_does_not_delay_loud_audio():
    # der laute Teil des ersten Stücks kommt sofort, nicht erst nach dem nächsten Stück
    gen = trim_trailing_silence(iter([tone(0.08), tone(0.08)]), RATE)
    first = next(gen)
    assert len(first) >= int(0.07 * RATE)


def test_gate_then_trim_chain():
    x = np.concatenate([silence(0.3), tone(0.4), silence(0.6)])
    out = np.concatenate(list(trim_trailing_silence(gate_leading_silence(chunks_of(x), RATE), RATE)))
    assert len(out) < int(0.55 * RATE)


def test_clip_problem_flags_sound_after_pause():
    from agent_voice2.ack import clip_problem

    rate = 24000
    clean = np.concatenate([tone(0.6), silence(0.1)])
    assert clip_problem(clean, rate, "Ich höre.", "Ich höre.") is None
    babble = np.concatenate([tone(0.6), silence(0.45), tone(0.2)])
    assert clip_problem(babble, rate, "Ich höre.", "Ich höre.") == "Laut nach Pause"
    assert clip_problem(clean, rate, "Ich höre.", "Ich höre. Espier") == "Wortlaut"
    comma = np.concatenate([tone(0.4), silence(0.2), tone(0.4)])  # Kommapause bleibt erlaubt
    assert clip_problem(comma, rate, "Okay, verstanden.", "Okay, verstanden.") is None


def test_words_close_accepts_known_confusions_only():
    from agent_voice2.ack import words_close

    assert words_close("Yeah.", "Ja.")
    assert words_close("Yeah, genau.", "Ja, genau.")
    assert words_close("Again.", "Gern.")  # ein Wort ohne Zusammenhang: Parakeet rät
    assert words_close("Ich commit.", "Ich committe.")
    assert not words_close("Ich höre alle.", "Ich höre.")  # angehängt
    assert not words_close("Ich komme mit.", "Ich committe.")  # Wortzahl
    assert not words_close("Gun and Fa.", "Gern.")
