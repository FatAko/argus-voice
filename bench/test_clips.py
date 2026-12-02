"""Creates the test utterances of the self test: Pocket TTS (Kyutai, CC-BY-4.0) with its catalogue voice "michael", as
in the self test of the predecessor plugin - another voice and another model than the agent's own.

    uv run --with pocket-tts python bench/test_clips.py

Writes ``<lang>_<name>.wav`` (16 kHz) to the test clip folder (``bench/paths.py``); existing files are kept.
"""
from __future__ import annotations

import numpy as np
import soundfile as sf
import soxr

from paths import TEST_CLIPS

CLIPS = {
    "de": {"real": "Wie spät ist es gerade in Tokio?", "would_like": "Ich hätte gern", "um": "ähm",
           "overview": "eine Übersicht über meine Termine am Montag.",
           "cologne": "Erzähl mir bitte ausführlich, was man in Köln alles unternehmen kann.",
           "stop": "Stopp, warte mal bitte kurz.", "question": "Was ist eigentlich der Unterschied zwischen Git und GitHub?",
           "command": "Lösch bitte die Datei notizen punkt txt."},
    "en": {"real": "What time is it in Tokyo right now?", "would_like": "I would like", "um": "um",
           "overview": "an overview of my appointments on Monday.",
           "cologne": "Please tell me in detail what there is to do in Cologne.",
           "stop": "Stop, wait a second please.", "question": "What is actually the difference between Git and GitHub?",
           "command": "Please delete the file notes dot txt."},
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

    TEST_CLIPS.mkdir(parents=True, exist_ok=True)
    for lang, model_name in (("de", "german"), ("en", "english")):
        model = TTSModel.load_model(language=model_name)
        state = model.get_state_for_audio_prompt("michael")
        for name, text in CLIPS[lang].items():
            path = TEST_CLIPS / f"{lang}_{name}.wav"
            if path.exists():
                continue
            audio = model.generate_audio(state, text).numpy()
            sf.write(path, trim(soxr.resample(audio, 24000, 16000)), 16000)
            print(path.name, flush=True)


if __name__ == "__main__":
    main()
