"""Gelernte Qualitätsmaße für den Hörprüfstand (alle lokal, CPU, zusammen rund 0,6 GB).

| Maß | Modell | Was es misst | Lizenz |
|---|---|---|---|
| ``utmos`` | UTMOS22 strong (SpeechMOS-Port, wav2vec2-base) | geschätzte Natürlichkeit 1–5 (MOS), trainiert auf Hörurteilen zu Sprachsynthese | MIT |
| ``dnsmos_*`` | DNSMOS P.835 + P.808 (Microsoft, ONNX) | Signal, Hintergrund, Gesamt: Artefakte, Rauschen, Verzerrung (keine Natürlichkeit) | CC-BY-4.0 |
| ``lid_*`` | VoxLingua107 ECAPA (SpeechBrain) | Sprach-ID: ``lid_logodds`` = log p(Zielsprache) − log p(andere Sprache); fällt mit fremdem Akzent | Apache-2.0 |
| Sprecher | ECAPA VoxCeleb (SpeechBrain) | 192-d Sprecher-Einbettung: Konstanz der Stimme über Sätze, Nähe zu Referenzen | Apache-2.0 |

Einzelsätze streuen bei allen Schätzern stark; aussagekräftig sind Mittelwerte je System über alle Sätze (mit
Bootstrap-Konfidenzintervall, siehe ``bericht.py``).
"""
from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
MODELS = Path.home() / ".claude" / "agent-voice-v2" / "bench-models"
HF = Path.home() / ".cache" / "huggingface" / "hub"


def _snapshot(repo: str) -> Path:
    base = HF / ("models--" + repo.replace("/", "--")) / "snapshots"
    snaps = sorted(base.iterdir(), key=lambda p: p.stat().st_mtime)
    return snaps[-1]


# ------------------------------------------------------------------------------------------ UTMOS
@lru_cache(maxsize=1)
def _utmos():
    import torch

    sys.path.insert(0, str(ROOT / "bench" / "thirdparty"))
    from speechmos.utmos22.strong.model import UTMOS22Strong

    torch.set_num_threads(4)
    model = UTMOS22Strong()
    state = torch.load(MODELS / "utmos22_strong_step7459_v1.pt", map_location="cpu", weights_only=True)
    model.load_state_dict(state)
    model.eval()
    return model


def utmos(audio16: np.ndarray) -> float:
    import torch

    with torch.inference_mode():
        x = torch.from_numpy(audio16.astype(np.float32))[None]
        return float(_utmos()(x, 16000).item())


# ------------------------------------------------------------------------------------------ DNSMOS
_P835 = None
_P808 = None
_SEG = 144160  # 9,01 s bei 16 kHz


def _dnsmos_sessions():
    global _P835, _P808
    if _P835 is None:
        import onnxruntime as ort

        so = ort.SessionOptions()
        so.intra_op_num_threads = 2
        so.log_severity_level = 3
        _P835 = ort.InferenceSession(str(MODELS / "sig_bak_ovr.onnx"), so, providers=["CPUExecutionProvider"])
        _P808 = ort.InferenceSession(str(MODELS / "model_v8.onnx"), so, providers=["CPUExecutionProvider"])
    return _P835, _P808


def _melspec_p808(audio: np.ndarray) -> np.ndarray:
    import librosa

    mel = librosa.feature.melspectrogram(y=audio, sr=16000, n_fft=321, hop_length=160, n_mels=120)
    mel = (librosa.power_to_db(mel, ref=np.max) + 40) / 40
    return mel.T


def dnsmos(audio16: np.ndarray) -> dict:
    """DNSMOS wie ``dnsmos_local.py`` (nicht personalisiert): Mittel über 9-s-Fenster mit 1 s Versatz."""
    p835, p808 = _dnsmos_sessions()
    audio = audio16.astype(np.float32)
    while len(audio) < _SEG:  # kurze Aufnahmen wie im Original wiederholen
        audio = np.concatenate([audio, audio16.astype(np.float32)])
    num_hops = int(np.floor(len(audio) / 16000) - 9.01) + 1
    sig, bak, ovr, p808v = [], [], [], []
    for i in range(max(1, num_hops)):
        seg = audio[i * 16000: i * 16000 + _SEG]
        if len(seg) < _SEG:
            continue
        s, b, o = p835.run(None, {"input_1": seg[None]})[0][0]
        mel = _melspec_p808(seg[:-160])[None].astype(np.float32)
        p = p808.run(None, {"input_1": mel})[0][0][0]
        sig.append(np.poly1d([-0.08397278, 1.22083953, 0.0052439])(s))
        bak.append(np.poly1d([-0.13166888, 1.60915514, -0.39604546])(b))
        ovr.append(np.poly1d([-0.06766283, 1.11546468, 0.04602535])(o))
        p808v.append(p)
    return {"dnsmos_sig": round(float(np.mean(sig)), 3), "dnsmos_bak": round(float(np.mean(bak)), 3),
            "dnsmos_ovr": round(float(np.mean(ovr)), 3), "dnsmos_p808": round(float(np.mean(p808v)), 3)}


# ------------------------------------------------------------------------------------------ Sprach-ID
@lru_cache(maxsize=1)
def _lid():
    from speechbrain.inference.classifiers import EncoderClassifier

    src = _snapshot("speechbrain/lang-id-voxlingua107-ecapa")
    model = EncoderClassifier.from_hparams(source=str(src), savedir=str(MODELS / "sb-lid"), run_opts={"device": "cpu"})
    labels = [model.hparams.label_encoder.decode_ndim(i) for i in range(107)]
    idx = {lab.split(":")[0]: i for i, lab in enumerate(labels)}
    return model, idx


def lid(audio16: np.ndarray, lang: str) -> dict:
    import torch

    model, idx = _lid()
    with torch.inference_mode():
        out = model.classify_batch(torch.from_numpy(audio16.astype(np.float32))[None])
    logp = out[0][0].numpy()  # log-Wahrscheinlichkeiten über 107 Sprachen
    logp = logp - np.logaddexp.reduce(logp)
    other = "en" if lang == "de" else "de"
    return {"lid_p": round(float(np.exp(logp[idx[lang]])), 4),
            "lid_logodds": round(float(logp[idx[lang]] - logp[idx[other]]), 3),
            "lid_top": model.hparams.label_encoder.decode_ndim(int(np.argmax(logp))).split(":")[0]}


# ------------------------------------------------------------------------------------------ Sprecher
@lru_cache(maxsize=1)
def _spk():
    from speechbrain.inference.speaker import EncoderClassifier

    src = _snapshot("speechbrain/spkrec-ecapa-voxceleb")
    return EncoderClassifier.from_hparams(source=str(src), savedir=str(MODELS / "sb-spk"), run_opts={"device": "cpu"})


def speaker_embedding(audio16: np.ndarray) -> np.ndarray:
    import torch

    with torch.inference_mode():
        emb = _spk().encode_batch(torch.from_numpy(audio16.astype(np.float32))[None])
    v = emb[0, 0].numpy().astype(np.float32)
    return v / (np.linalg.norm(v) + 1e-9)
