"""Voice bench: measures speech synthesis objectively, sentence by sentence, on the same test sentences.

    python bench/voice_bench.py <candidates>/<system> [...] --lang de [--metrics wer,prosody,signal,...]

Every folder holds ``<id>.wav`` for the sentences of ``bench/corpus/sentences.json`` (language ``--lang``). The result
per system goes to ``<folder>/measurement.json`` (per sentence and summarized); ``voice_report.py`` builds the overview
of all measured systems.

Measures (per sentence, then the median over all sentences):

- ``wer``: intelligibility. Parakeet TDT v3 recognizes the recording again; word error rate against the text after
  normalization (lower case, no punctuation, numbers spelled out), plus the character error rate without spaces.
- ``prosody``: melody and tempo with Praat (parselmouth): pitch range in semitones (5th to 95th percentile), pitch
  movement (standard deviation of the semitone steps per 10 ms), syllables per second of speaking time, share of
  pauses. Natural speech typically spans 6 to 12 semitones; monotonous synthesis stays clearly below.
- ``signal``: level of the speech parts (dBFS), clipping, bandwidth (99.5 % energy bound in kHz), leading silence.
- ``utmos``, ``dnsmos``, ``lid``, ``speaker``: learned quality measures, see ``metrics.py``.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from paths import load_corpus


def load_wav(path: Path, rate: int | None = None) -> tuple[np.ndarray, int]:
    audio, sr = sf.read(path, dtype="float32", always_2d=True)
    audio = audio.mean(axis=1)
    if rate and sr != rate:
        import soxr

        audio = soxr.resample(audio, sr, rate)
        sr = rate
    return audio.astype(np.float32), sr


# ------------------------------------------------------------------------------------------ intelligibility
_ASR = None


def _asr():
    global _ASR
    if _ASR is None:
        import mlx.core as mx
        from parakeet_mlx import from_pretrained
        from parakeet_mlx.audio import get_logmel

        model = from_pretrained("mlx-community/parakeet-tdt-0.6b-v3", dtype=mx.bfloat16)
        mx.set_cache_limit(256 * 1024**2)

        def run(audio16: np.ndarray) -> str:
            audio16 = np.concatenate([np.zeros(4000, np.float32), audio16, np.zeros(8000, np.float32)])
            mel = get_logmel(mx.array(audio16), model.preprocessor_config)
            return model.generate(mel)[0].text.strip()

        _ASR = run
    return _ASR


def _spell_numbers(text: str, lang: str) -> str:
    from num2words import num2words

    def one(m: re.Match) -> str:
        raw = m.group(0)
        try:
            if re.fullmatch(r"\d+[.,]\d+", raw):
                whole, frac = re.split(r"[.,]", raw)
                sep = " komma " if lang == "de" else " point "
                return num2words(int(whole), lang=lang) + sep + " ".join(num2words(int(d), lang=lang) for d in frac)
            return num2words(int(raw.replace(".", "").replace(",", "")), lang=lang)
        except Exception:
            return raw

    return re.sub(r"\d+(?:[.,]\d+)?", one, text)


_MONTHS_DE = "januar|februar|märz|april|mai|juni|juli|august|september|oktober|november|dezember"


def _canon_numbers(text: str, lang: str) -> str:
    """Brings the spellings the recognizer chooses for spoken numbers into the spelled-out form."""
    from num2words import num2words

    def w(n: int, **kw) -> str:
        try:
            return num2words(n, lang=lang, **kw)
        except Exception:
            return str(n)

    if lang == "de":
        # "18:57 Uhr" -> "achtzehn Uhr siebenundfünfzig"
        text = re.sub(r"\b(\d{1,2}):(\d{2})\s*Uhr", lambda m: f"{w(int(m[1]))} Uhr {w(int(m[2]))}", text)
        # "14. November" -> "vierzehnten November" (a date after "den"/"am" is dative/accusative)
        text = re.sub(rf"\b(\d{{1,2}})\.\s*(?=({_MONTHS_DE}))",
                      lambda m: w(int(m[1]), to="ordinal") + "n ", text, flags=re.I)
        text = re.sub(r"\b(\d{1,3}(?:\.\d{3})+)\b", lambda m: m[1].replace(".", ""), text)  # 3.000 -> 3000
    else:
        text = re.sub(r"\b(\d{1,2}):(\d{2})\b", lambda m: f"{w(int(m[1]))} {w(int(m[2]))}", text)
        text = re.sub(r"\b(\d+)(st|nd|rd|th)\b", lambda m: w(int(m[1]), to="ordinal"), text)
        text = re.sub(r"\b(\d{1,3}(?:,\d{3})+)\b", lambda m: m[1].replace(",", ""), text)
    return text


def norm_words(text: str, lang: str) -> list[str]:
    text = _canon_numbers(text, lang)
    text = text.replace("%", " prozent " if lang == "de" else " percent ").replace("€", " euro ")
    text = _spell_numbers(text, lang).lower()
    text = text.replace("-", " ")
    words = re.findall(r"[a-zäöüß']+", text)
    return [w.strip("'") for w in words if w.strip("'")]


def metric_wer(audio: np.ndarray, sr: int, text: str, lang: str) -> dict:
    import jiwer

    audio16 = audio if sr == 16000 else load_resampled(audio, sr, 16000)
    hyp = _asr()(audio16)
    ref_w, hyp_w = norm_words(text, lang), norm_words(hyp, lang)
    if not ref_w:
        return {"asr": hyp}
    # compounds: "fünfhundertzehn" against "fünfhundert zehn" is no listening error -> CER without spaces as well
    wer = jiwer.wer(" ".join(ref_w), " ".join(hyp_w) or "∅")
    cer = jiwer.cer("".join(ref_w), "".join(hyp_w) or "∅")
    return {"asr": hyp, "wer": round(wer, 4), "cer": round(cer, 4)}


def load_resampled(audio: np.ndarray, sr: int, rate: int) -> np.ndarray:
    import soxr

    return soxr.resample(audio, sr, rate).astype(np.float32)


# ------------------------------------------------------------------------------------------ prosody
def syllables(text: str) -> int:
    return len(re.findall(r"[aeiouyäöü]+", text.lower()))


def metric_prosody(audio: np.ndarray, sr: int, text: str, lang: str) -> dict:
    import parselmouth

    snd = parselmouth.Sound(audio.astype(np.float64), sampling_frequency=sr)
    pitch = snd.to_pitch_ac(time_step=0.01, pitch_floor=60, pitch_ceiling=500)
    f0 = pitch.selected_array["frequency"]
    voiced = f0[f0 > 0]
    out: dict = {}
    if len(voiced) >= 10:
        st = 12 * np.log2(voiced / np.median(voiced))
        out["f0_median_hz"] = round(float(np.median(voiced)), 1)
        out["f0_range_st"] = round(float(np.percentile(st, 95) - np.percentile(st, 5)), 2)
        # movement: semitone steps between neighbouring voiced 10 ms frames
        idx = np.where(f0 > 0)[0]
        steps = []
        for a, b in zip(idx[:-1], idx[1:]):
            if b == a + 1:
                steps.append(12 * np.log2(f0[b] / f0[a]))
        if steps:
            out["f0_motion_st"] = round(float(np.std(steps)), 3)
    # speaking time from the intensity: frames above (peak - 30 dB) count as speech
    inten = snd.to_intensity(minimum_pitch=75, time_step=0.01)
    db = inten.values[0]
    if len(db):
        active = db > (db.max() - 30)
        speech_s = float(active.sum()) * 0.01
        total_s = len(audio) / sr
        if speech_s > 0.2:
            out["syllables_per_s"] = round(syllables(text) / speech_s, 2)
        # inner pauses: between the first and the last active frame
        nz = np.where(active)[0]
        if len(nz) > 1:
            inner = active[nz[0]: nz[-1] + 1]
            out["pause_share"] = round(float(1 - inner.mean()), 3)
        out["duration_s"] = round(total_s, 2)
    return out


# ------------------------------------------------------------------------------------------ signal
def metric_signal(audio: np.ndarray, sr: int, text: str, lang: str) -> dict:
    n = len(audio) // 480 * 480
    frames = audio[:n].reshape(-1, 480)
    e = np.sqrt((frames**2).mean(axis=1) + 1e-12)
    active = e > 0.1 * e.max()
    level = 20 * np.log10(float(np.sqrt((frames[active] ** 2).mean())) + 1e-9) if active.any() else -120.0
    first = int(np.argmax(active)) * 480 / sr if active.any() else 0.0
    clip = float((np.abs(audio) >= 0.999).mean())
    spec = np.abs(np.fft.rfft(audio * np.hanning(len(audio)))) ** 2
    cum = np.cumsum(spec) / (spec.sum() + 1e-12)
    bw = float(np.searchsorted(cum, 0.995)) / len(cum) * sr / 2 / 1000
    return {"level_dbfs": round(level, 1), "clipped": round(clip, 5), "bandwidth_khz": round(bw, 2),
            "leading_silence_ms": round(first * 1000)}


def _audio16(audio: np.ndarray, sr: int) -> np.ndarray:
    return audio if sr == 16000 else load_resampled(audio, sr, 16000)


def metric_utmos(audio: np.ndarray, sr: int, text: str, lang: str) -> dict:
    from metrics import utmos

    return {"utmos": round(utmos(_audio16(audio, sr)), 3)}


def metric_dnsmos(audio: np.ndarray, sr: int, text: str, lang: str) -> dict:
    from metrics import dnsmos

    return dnsmos(_audio16(audio, sr))


def metric_lid(audio: np.ndarray, sr: int, text: str, lang: str) -> dict:
    from metrics import lid

    return lid(_audio16(audio, sr), lang)


def metric_speaker(audio: np.ndarray, sr: int, text: str, lang: str) -> dict:
    from metrics import speaker_embedding

    return {"_spk": speaker_embedding(_audio16(audio, sr)).round(5).tolist()}


METRICS = {"wer": metric_wer, "prosody": metric_prosody, "signal": metric_signal, "utmos": metric_utmos,
           "dnsmos": metric_dnsmos, "lid": metric_lid, "speaker": metric_speaker}


def summarize(per: dict[str, dict]) -> dict:
    keys = sorted({k for v in per.values() for k, x in v.items() if isinstance(x, (int, float)) and not k.startswith("_")})
    out = {}
    for k in keys:
        vals = [v[k] for v in per.values() if isinstance(v.get(k), (int, float))]
        if vals:
            out[k] = {"median": round(statistics.median(vals), 4), "mean": round(statistics.fmean(vals), 4),
                      "n": len(vals)}
    # consistency of the voice: mean cosine similarity of every sentence to the mean of all sentences
    embs = [np.array(v["_spk"]) for v in per.values() if "_spk" in v]
    if len(embs) >= 3:
        m = np.mean(embs, axis=0)
        m /= np.linalg.norm(m) + 1e-9
        sims = [float(e @ m) for e in embs]
        out["speaker_consistency"] = {"median": round(statistics.median(sims), 4), "mean": round(statistics.fmean(sims), 4),
                                      "n": len(sims)}
    return out


def measure_dir(d: Path, lang: str, metrics: list[str], corpus: list[dict], corpus_name: str = "sentences") -> dict:
    result_file = d / "measurement.json"
    old = json.loads(result_file.read_text(encoding="utf-8")) if result_file.exists() else {}
    per: dict[str, dict] = old.get("sentences", {})
    for item in corpus:
        wav = d / f"{item['id']}.wav"
        if not wav.exists():
            continue
        audio, sr = load_wav(wav)
        row = per.setdefault(item["id"], {})
        for m in metrics:
            try:
                row.update(METRICS[m](audio, sr, item[lang], lang))
            except Exception as exc:  # one measure must not end the run
                row[f"{m}_error"] = f"{type(exc).__name__}: {exc}"
    res = {"system": d.name, "lang": lang, "corpus": corpus_name, "measured": time.strftime("%Y-%m-%d %H:%M"),
           "sentences": per, "summary": summarize(per)}
    result_file.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--lang", choices=["de", "en"], required=True)
    ap.add_argument("--metrics", default="wer,prosody,signal,utmos,dnsmos,lid,speaker")
    ap.add_argument("--corpus", default="sentences", help="name in bench/corpus/ (sentences, thorsten)")
    args = ap.parse_args()
    corpus = load_corpus(args.corpus)
    metrics = [m.strip() for m in args.metrics.split(",") if m.strip()]
    for name in args.dirs:
        res = measure_dir(Path(name), args.lang, metrics, corpus, args.corpus)
        show = {k: v["median"] for k, v in res["summary"].items()}
        print(res["system"], json.dumps(show, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    sys.exit(main())
