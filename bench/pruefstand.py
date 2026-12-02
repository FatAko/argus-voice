"""Hörprüfstand: misst Sprachausgabe-Kandidaten objektiv, Satz für Satz, gegen dieselben Testsätze.

    python bench/pruefstand.py ~/.claude/agent-voice-v2/kandidaten/<system> [...] --lang de [--metrics wer,prosodie,signal]

Jedes Verzeichnis enthält ``<id>.wav`` zu den Sätzen aus ``bench/corpus/saetze.json`` (Sprache ``--lang``).
Ergebnisse je System: ``<verzeichnis>/messung.json`` (je Satz und zusammengefasst). Eine Übersicht über alle
gemessenen Systeme schreibt ``bench/bericht.py``.

Messgrößen (je Satz, dann Median über alle Sätze):

- ``wer``: Verständlichkeit. Parakeet TDT v3 erkennt die Aufnahme wieder; Wortfehlerrate gegen den Text, nach
  Normalisierung (Kleinschreibung, Satzzeichen weg, Ziffern ausgeschrieben).
- ``prosodie``: Satzmelodie und Tempo mit Praat (parselmouth): Tonhöhenumfang in Halbtönen (5. bis 95. Perzentil),
  Tonhöhen-Bewegung (Standardabweichung der Halbtonschritte je 10 ms), Silben je Sekunde Sprechzeit, Anteil Pausen.
  Natürliche Sprache hat typisch 6 bis 12 Halbtöne Umfang; monotone Synthese liegt deutlich darunter.
- ``signal``: Pegel der Sprachabschnitte (dBFS), Übersteuerung, Bandbreite (95-%-Energiegrenze in kHz),
  Stille am Anfang.
- weitere Messgrößen (MOS-Schätzer, Muttersprachlichkeit) hängen sich über ``METRICS`` an.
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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
CORPUS = ROOT / "bench" / "corpus" / "saetze.json"


def load_corpus(name: str = "saetze") -> list[dict]:
    path = ROOT / "bench" / "corpus" / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8"))["saetze"]


def load_wav(path: Path, rate: int | None = None) -> tuple[np.ndarray, int]:
    audio, sr = sf.read(path, dtype="float32", always_2d=True)
    audio = audio.mean(axis=1)
    if rate and sr != rate:
        import soxr

        audio = soxr.resample(audio, sr, rate)
        sr = rate
    return audio.astype(np.float32), sr


# ------------------------------------------------------------------------------------------ Verständlichkeit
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
    """Schreibweisen, die die Erkennung für gesprochene Zahlen wählt, auf die ausgeschriebene Form bringen."""
    from num2words import num2words

    def w(n: int, **kw) -> str:
        try:
            return num2words(n, lang=lang, **kw)
        except Exception:
            return str(n)

    if lang == "de":
        # „18:57 Uhr“ -> „achtzehn Uhr siebenundfünfzig“
        text = re.sub(r"\b(\d{1,2}):(\d{2})\s*Uhr", lambda m: f"{w(int(m[1]))} Uhr {w(int(m[2]))}", text)
        # „14. November“ -> „vierzehnten November“ (Datum nach „den“/„am“ steht im Dativ/Akkusativ)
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
    # Komposita: „fünfhundertzehn“ gegen „fünfhundert zehn“ ist kein Hörfehler -> CER ohne Leerzeichen als Zweitwert
    wer = jiwer.wer(" ".join(ref_w), " ".join(hyp_w) or "∅")
    cer = jiwer.cer("".join(ref_w), "".join(hyp_w) or "∅")
    return {"asr": hyp, "wer": round(wer, 4), "cer": round(cer, 4)}


def load_resampled(audio: np.ndarray, sr: int, rate: int) -> np.ndarray:
    import soxr

    return soxr.resample(audio, sr, rate).astype(np.float32)


# ------------------------------------------------------------------------------------------ Prosodie
def syllables(text: str) -> int:
    return len(re.findall(r"[aeiouyäöü]+", text.lower()))


def metric_prosodie(audio: np.ndarray, sr: int, text: str, lang: str) -> dict:
    import parselmouth

    snd = parselmouth.Sound(audio.astype(np.float64), sampling_frequency=sr)
    pitch = snd.to_pitch_ac(time_step=0.01, pitch_floor=60, pitch_ceiling=500)
    f0 = pitch.selected_array["frequency"]
    voiced = f0[f0 > 0]
    out: dict = {}
    if len(voiced) >= 10:
        st = 12 * np.log2(voiced / np.median(voiced))
        out["f0_median_hz"] = round(float(np.median(voiced)), 1)
        out["f0_umfang_ht"] = round(float(np.percentile(st, 95) - np.percentile(st, 5)), 2)
        # Bewegung: Halbtonschritte zwischen benachbarten stimmhaften 10-ms-Rahmen
        idx = np.where(f0 > 0)[0]
        steps = []
        for a, b in zip(idx[:-1], idx[1:]):
            if b == a + 1:
                steps.append(12 * np.log2(f0[b] / f0[a]))
        if steps:
            out["f0_bewegung_ht"] = round(float(np.std(steps)), 3)
    # Sprechzeit über Intensität: Rahmen über (Spitze - 30 dB) zählen als Sprache
    inten = snd.to_intensity(minimum_pitch=75, time_step=0.01)
    db = inten.values[0]
    if len(db):
        active = db > (db.max() - 30)
        speech_s = float(active.sum()) * 0.01
        total_s = len(audio) / sr
        if speech_s > 0.2:
            out["silben_pro_s"] = round(syllables(text) / speech_s, 2)
        # Pausen im Inneren: zwischen erstem und letztem aktiven Rahmen
        nz = np.where(active)[0]
        if len(nz) > 1:
            inner = active[nz[0]: nz[-1] + 1]
            out["pausenanteil"] = round(float(1 - inner.mean()), 3)
        out["dauer_s"] = round(total_s, 2)
    return out


# ------------------------------------------------------------------------------------------ Signal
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
    return {"pegel_dbfs": round(level, 1), "uebersteuert": round(clip, 5), "bandbreite_khz": round(bw, 2),
            "stille_anfang_ms": round(first * 1000)}


def _audio16(audio: np.ndarray, sr: int) -> np.ndarray:
    return audio if sr == 16000 else load_resampled(audio, sr, 16000)


def metric_utmos(audio: np.ndarray, sr: int, text: str, lang: str) -> dict:
    from metriken import utmos

    return {"utmos": round(utmos(_audio16(audio, sr)), 3)}


def metric_dnsmos(audio: np.ndarray, sr: int, text: str, lang: str) -> dict:
    from metriken import dnsmos

    return dnsmos(_audio16(audio, sr))


def metric_lid(audio: np.ndarray, sr: int, text: str, lang: str) -> dict:
    from metriken import lid

    return lid(_audio16(audio, sr), lang)


def metric_sprecher(audio: np.ndarray, sr: int, text: str, lang: str) -> dict:
    from metriken import speaker_embedding

    return {"_spk": speaker_embedding(_audio16(audio, sr)).round(5).tolist()}


METRICS = {"wer": metric_wer, "prosodie": metric_prosodie, "signal": metric_signal, "utmos": metric_utmos,
           "dnsmos": metric_dnsmos, "lid": metric_lid, "sprecher": metric_sprecher}


def summarize(per: dict[str, dict]) -> dict:
    keys = sorted({k for v in per.values() for k, x in v.items() if isinstance(x, (int, float)) and not k.startswith("_")})
    out = {}
    for k in keys:
        vals = [v[k] for v in per.values() if isinstance(v.get(k), (int, float))]
        if vals:
            out[k] = {"median": round(statistics.median(vals), 4), "mittel": round(statistics.fmean(vals), 4),
                      "n": len(vals)}
    # Konstanz der Stimme: mittlere Kosinus-Ähnlichkeit jedes Satzes zum Mittel aller Sätze
    embs = [np.array(v["_spk"]) for v in per.values() if "_spk" in v]
    if len(embs) >= 3:
        m = np.mean(embs, axis=0)
        m /= np.linalg.norm(m) + 1e-9
        sims = [float(e @ m) for e in embs]
        out["sprecher_konstanz"] = {"median": round(statistics.median(sims), 4), "mittel": round(statistics.fmean(sims), 4),
                                    "n": len(sims)}
    return out


def measure_dir(d: Path, lang: str, metrics: list[str], corpus: list[dict]) -> dict:
    result_file = d / "messung.json"
    old = json.loads(result_file.read_text(encoding="utf-8")) if result_file.exists() else {}
    per: dict[str, dict] = old.get("saetze", {})
    for item in corpus:
        wav = d / f"{item['id']}.wav"
        if not wav.exists():
            continue
        audio, sr = load_wav(wav)
        row = per.setdefault(item["id"], {})
        for m in metrics:
            try:
                row.update(METRICS[m](audio, sr, item[lang], lang))
            except Exception as exc:  # eine Messgröße darf den Lauf nicht beenden
                row[f"{m}_fehler"] = f"{type(exc).__name__}: {exc}"
    res = {"system": d.name, "sprache": lang, "gemessen": time.strftime("%Y-%m-%d %H:%M"), "saetze": per,
           "zusammen": summarize(per)}
    result_file.write_text(json.dumps(res, indent=1, ensure_ascii=False), encoding="utf-8")
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--lang", choices=["de", "en"], required=True)
    ap.add_argument("--metrics", default="wer,prosodie,signal,utmos,dnsmos,lid,sprecher")
    ap.add_argument("--corpus", default="saetze", help="Name in bench/corpus/ (saetze, thorsten)")
    args = ap.parse_args()
    corpus = load_corpus(args.corpus)
    metrics = [m.strip() for m in args.metrics.split(",") if m.strip()]
    for name in args.dirs:
        res = measure_dir(Path(name), args.lang, metrics, corpus)
        z = res["zusammen"]
        show = {k: v["median"] for k, v in z.items()}
        print(res["system"], json.dumps(show, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    sys.exit(main())
