"""Stimmwahl beim Start: Fehlt Phonon Deutsch, spricht nie das englische Modell Deutsch (ohne Modelle, mit Ersatz)."""
import argparse

import agent_voice2.__main__ as m


class FakeVoice:
    def __init__(self, spec, *a, **k):
        self.spec = spec


def args(**kw):
    base = dict(backend="phonon", voice_de=None, voice_en=None, model_de=None, model_en=None, tts_device="metal")
    base.update(kw)
    return argparse.Namespace(**base)


def patch(monkeypatch, cached):
    import agent_voice2.voice as v
    import agent_voice2.zonos_voice as z

    monkeypatch.setattr(m, "_model_cached", lambda model: cached(model))
    monkeypatch.setattr(v, "PhononVoice", lambda specs, **k: FakeVoice(("phonon", [s.lang for s in specs])))
    monkeypatch.setattr(z, "ZonosVoice", lambda voices, **k: FakeVoice(("zonos", voices)))
    monkeypatch.setattr(v, "VoiceRouter", lambda d: FakeVoice(("router", {k: x.spec for k, x in d.items()})))


def test_phonon_without_german_model_uses_zonos_for_german(monkeypatch):
    patch(monkeypatch, lambda model: "40m-de" not in model)
    voice = m.build_voice(args())
    kind, routes = voice.spec
    assert kind == "router"
    assert routes["de"] == ("zonos", {"de": "liesel"})
    assert routes["en"] == ("phonon", ["en"])


def test_fallback_keeps_a_zonos_voice_choice(monkeypatch):
    patch(monkeypatch, lambda model: "40m-de" not in model)
    monkeypatch.setattr(m, "_zonos_voice_known", lambda name: name == "wolfgang")
    assert m.build_voice(args(voice_de="wolfgang")).spec[1]["de"] == ("zonos", {"de": "wolfgang"})
    assert m.build_voice(args(voice_de="Anton")).spec[1]["de"] == ("zonos", {"de": "liesel"})  # Phonon-Name


def test_phonon_with_both_models_stays_phonon(monkeypatch):
    patch(monkeypatch, lambda model: True)
    assert m.build_voice(args()).spec == ("phonon", ["de", "en"])


def test_zonos_voice_known_for_builtin_names():
    # mitgelieferte ZONOS3-Stimmen liegen im Hugging-Face-Cache (wenn das Modell geladen ist)
    if m._zonos_voice_known("liesel"):
        assert m._zonos_voice_known("wolfgang")
        assert not m._zonos_voice_known("annika")
