"""CREPE "tiny" pitch tracker without PyTorch: the network runs with onnxruntime, the rest is numpy.

Same steps and numbers as torchcrepe.predict(..., model="tiny", decoder=viterbi, pad=True, batch_size=512),
so the classifier sees the same pitch it was trained on. crepe-tiny.onnx is the torchcrepe tiny network
(MIT licence) exported to ONNX.
"""
from __future__ import annotations

import os

import numpy as np

SR = 16000
WINDOW = 1024
BATCH = 512  # torchcrepe decodes each batch of frames on its own
CENTS_PER_BIN = 20
CENTS_BIN0 = 1997.3794084376191
ONNX_PATH = os.path.join(os.path.dirname(__file__), "crepe-tiny.onnx")

_session = None
_log_trans = None


def _net():
    global _session
    if _session is None:
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.log_severity_level = 3
        _session = ort.InferenceSession(ONNX_PATH, opts, providers=["CPUExecutionProvider"])
    return _session


def _bin(freq: float, ceil: bool = False) -> int:
    b = (1200 * np.log2(freq / 10.0) - CENTS_BIN0) / CENTS_PER_BIN
    return int(np.ceil(b) if ceil else np.floor(b))


def _transition():
    """log of torchcrepe's Viterbi transition (a note moves at most 11 bins = 220 cents per frame)."""
    global _log_trans
    if _log_trans is None:
        idx = np.arange(360)
        t = np.maximum(12 - np.abs(idx[None, :] - idx[:, None]), 0).astype(float)
        t /= t.sum(1, keepdims=True)
        with np.errstate(divide="ignore"):
            _log_trans = np.log(t)
    return _log_trans


def _viterbi(prob: np.ndarray) -> np.ndarray:
    """prob (frames, 360) -> best bin path, like librosa.sequence.viterbi with a uniform start."""
    lt = _transition()
    n = len(prob)
    with np.errstate(divide="ignore"):
        lp = np.log(prob + 1e-300)
    back = np.zeros((n, 360), dtype=np.int32)
    v = lp[0] + np.log(1.0 / 360)
    for t in range(1, n):
        s = v[:, None] + lt  # from state j (rows) to state i (columns)
        back[t] = s.argmax(0)
        v = s[back[t], np.arange(360)] + lp[t]
    path = np.empty(n, dtype=np.int64)
    path[-1] = int(v.argmax())
    for t in range(n - 1, 0, -1):
        path[t - 1] = back[t, path[t]]
    return path


def _median3(x: np.ndarray) -> np.ndarray:
    if len(x) < 3:
        return x
    p = np.pad(x, 1, mode="reflect")
    return np.median(np.stack([p[:-2], p[1:-1], p[2:]]), axis=0)


def predict(audio: np.ndarray, hop: int = 160, fmin: float = 50.0, fmax: float = 1100.0):
    """f0 in Hz and periodicity (0-1), one value per hop, for 16 kHz mono float audio."""
    total = 1 + len(audio) // hop
    x = np.pad(audio.astype(np.float32), (WINDOW // 2, WINDOW // 2))
    lo, hi = _bin(fmin), _bin(fmax, ceil=True)
    rng = np.random.default_rng(0)  # fixed dither: the same file always gives the same answer
    f0s, pers = [], []
    for i in range(0, total, BATCH):
        n = min(BATCH, total - i)
        idx = (i + np.arange(n))[:, None] * hop + np.arange(WINDOW)[None, :]
        frames = x[idx]
        frames = frames - frames.mean(1, keepdims=True)
        frames = frames / np.maximum(1e-10, frames.std(1, ddof=1, keepdims=True))
        probs = _net().run(None, {"frames": frames.astype(np.float32)})[0].astype(np.float64)
        probs[:, :lo] = -np.inf
        probs[:, hi:] = -np.inf
        e = np.exp(probs - probs.max(1, keepdims=True))
        bins = _viterbi(e / e.sum(1, keepdims=True))
        cents = CENTS_PER_BIN * bins + CENTS_BIN0 + rng.triangular(-CENTS_PER_BIN, 0, CENTS_PER_BIN, n)
        f0s.append(10 * 2 ** (cents / 1200))
        pers.append(probs[np.arange(n), bins])
    return np.concatenate(f0s), _median3(np.concatenate(pers))
