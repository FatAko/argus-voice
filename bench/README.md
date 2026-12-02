# Measurements

Tools that measure the plugin as it ships, and the results the [report](../paper/argus-voice.pdf) is built from.
Nothing here is needed to use the plugin.

## Setup

The tools run with the plugin's Python environment plus the development dependencies (PyTorch, SpeechBrain, librosa,
jiwer, Praat), about 1 GB more:

```bash
UV_PROJECT_ENVIRONMENT=~/.claude/argus-voice/venv uv sync --project engine --frozen --inexact
PY=~/.claude/argus-voice/venv/bin/python
$PY bench/metrics.py                                   # downloads the quality models once (about 0.6 GB)
uv run --with pocket-tts python bench/test_clips.py    # spoken test utterances for the self test
```

Recordings, quality models and run logs live outside the repository, under `~/.claude/argus-voice`
(see [paths.py](paths.py)); the repository keeps the inputs (`corpus/`) and the results (`results/`).

## Tools

| Tool | What it does |
|---|---|
| `self_test.py` | the engine without Claude: noise, thinking pauses, provisional submit, end-of-turn latency, interrupting with and without loudspeaker echo |
| `end_to_end.py` | real Claude Code sessions: 24 spoken requests per language, latency per round and where the time goes |
| `compare.py` | end-to-end runs side by side |
| `voice_corpus.py`, `macos_corpus.py` | speak a test corpus with the engine's voice or a macOS voice |
| `voice_bench.py` | per sentence: intelligibility (Parakeet hears the recording again), UTMOS, DNSMOS, language ID, speaker consistency, prosody, signal |
| `accent.py` | pronunciation distance to a native German speaker saying the same sentence (after Bartelds et al., 2022) |
| `voice_report.py` | overview of all measured voices with bootstrap confidence intervals; `--collect` copies results into `results/voices` |
| `conversation_samples.py`, `check_samples.py` | whole replies through the real speech output (the files in [samples/](../samples)), and their check |
| `check_phrases.py` | checks the cached acknowledgements and short phrases |
| `first_clause.py`, `asr_boost.py` | single experiments: the early first clause; beam search with word boosting |
| `engine_driver.py`, `paths.py`, `metrics.py` | shared code |

## Inputs

| File | Content |
|---|---|
| `corpus/sentences.json` | 24 test sentences, German and English (short answers, explanations, questions, emotion, technical terms, numbers, a long sentence) |
| `corpus/requests.json`, `corpus/test_project/` | the 24 spoken requests of the end-to-end run and the small project the agent works in, unchanged from the predecessor plugin |
| `corpus/thorsten.json`, `corpus/thorsten-de/` | 40 sentences recorded by Thorsten Müller (Thorsten-Voice, CC0), the native reference of the accent measure |

## Results

| Path | Content |
|---|---|
| `results/self_test.md`, `.json` | the latest self test |
| `results/end_to_end/<lang>-<time>/` | round log, report and settings of every end-to-end run |
| `results/end_to_end/history/` | the runs of 2026-11-17 with the earlier voices (ZONOS3 Liesel, Phonon Hadley) and the predecessor plugin, field names translated |
| `results/voices/<system>/` | voice bench, timing and accent results per system (without audio) |
| `results/voices.md` | the overview `voice_report.py` writes |

To reproduce the report's numbers: `self_test.py`; `end_to_end.py --language de` and `--language en`;
`voice_corpus.py --lang de`, `--lang en` and `--lang de --corpus thorsten`; `voice_bench.py` and `accent.py` on the new
folders; `voice_report.py --collect`; then `python3 paper/make_numbers.py`.
