"""Outdated recognition jobs are dropped before they compute (without the model, with a stand-in for Parakeet)."""
import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from argus_voice.asr import ParakeetASR, Transcript


def fake_asr(block: threading.Event):
    asr = object.__new__(ParakeetASR)
    asr._pool = ThreadPoolExecutor(max_workers=1)
    asr._gen = 0
    asr._lock = threading.Lock()
    asr.last_t = asr.last_ms = 0.0
    asr.runs = []

    def run(audio, final=True):
        block.wait(2)
        asr.runs.append(len(audio))
        return Transcript("hallo", "de", 1.0, len(audio) / 16000)

    asr._run = run
    return asr


def test_stale_job_is_skipped_and_fresh_job_runs():
    block = threading.Event()
    asr = fake_asr(block)
    epoch = {"v": 1}
    busy = asr.submit(np.zeros(100, np.float32))  # occupies the worker thread
    old = asr.submit(np.zeros(200, np.float32), stale=lambda: epoch["v"] != 1)
    epoch["v"] = 2  # speech went on before the job's turn came
    new = asr.submit(np.zeros(300, np.float32), stale=lambda: epoch["v"] != 2)
    block.set()
    assert busy.result(2) is not None
    assert old.result(2) is None
    assert new.result(2).text == "hallo"
    assert asr.runs == [100, 300]


def test_plain_final_job_is_never_skipped():
    block = threading.Event()
    block.set()
    asr = fake_asr(block)
    assert asr.transcribe(np.zeros(50, np.float32)).text == "hallo"
