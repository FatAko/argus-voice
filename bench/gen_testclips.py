"""Testäußerungen für den Selbsttest erzeugen: Pocket TTS mit der Stimme „michael“, wie im Selbsttest des Vorgängers
(eine andere Stimme und ein anderes Modell als die des Agenten). Läuft mit der Umgebung des alten Plugins:

    ~/.claude/agent-voice/venv/bin/python bench/gen_testclips.py
"""
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr

OUT = Path.home() / ".claude" / "agent-voice-v2" / "testsaetze"
CLIPS = {
    "de": {"real": "Wie spät ist es gerade in Tokio?", "gern": "Ich hätte gern", "aehm": "ähm",
           "uebersicht": "eine Übersicht über meine Termine am Montag.",
           "koeln": "Erzähl mir bitte ausführlich, was man in Köln alles unternehmen kann.",
           "stopp": "Stopp, warte mal bitte kurz.", "frage": "Was ist eigentlich der Unterschied zwischen Git und GitHub?",
           "befehl": "Lösch bitte die Datei notizen punkt txt."},
    "en": {"real": "What time is it in Tokyo right now?", "like": "I would like", "um": "um",
           "overview": "an overview of my appointments on Monday.",
           "cologne": "Please tell me in detail what there is to do in Cologne.",
           "stop": "Stop, wait a second please.", "frage": "What is actually the difference between Git and GitHub?",
           "befehl": "Please delete the file notes dot txt."},
}


def trim(a: np.ndarray) -> np.ndarray:
    fr = 160
    e = np.array([np.abs(a[i:i + fr]).max() for i in range(0, max(1, len(a) - fr), fr)])
    thr = max(0.012, 0.03 * e.max())
    first = int(np.argmax(e >= thr))
    last = len(e) - int(np.argmax(e[::-1] >= thr))
    return a[max(0, first * fr - 320): min(len(a), last * fr + 320)].astype(np.float32)


def main() -> None:
    from pocket_tts import TTSModel

    OUT.mkdir(parents=True, exist_ok=True)
    for lang, model_name in (("de", "german"), ("en", "english")):
        model = TTSModel.load_model(language=model_name)
        state = model.get_state_for_audio_prompt("michael")
        for name, text in CLIPS[lang].items():
            path = OUT / f"{lang}_{name}.wav"
            if path.exists():
                continue
            audio = model.generate_audio(state, text).numpy()
            sf.write(path, trim(soxr.resample(audio, 24000, 16000)), 16000)
            print(path.name, flush=True)


if __name__ == "__main__":
    main()
