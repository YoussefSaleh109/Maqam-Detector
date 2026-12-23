"""What all the instruments play (numpy only): held bass notes without the drums, and two note profiles.

The sung line alone often misses the tonic; the bass and the accompaniment usually show it.
Every result is a histogram over one octave in 10-cent bins, bin 0 = C.
"""
import numpy as np

SR = 16000
NB = 120
C4 = 261.6256


def _smooth(h, sigma):
    x = np.arange(NB) * 10
    d = np.minimum(x, 1200 - x)
    k = np.exp(-0.5 * (d / sigma) ** 2)
    return np.real(np.fft.ifft(np.fft.fft(h) * np.fft.fft(k)))


def _spectrum(y, n, hop, bins):
    """Magnitude of the lowest `bins` frequencies per frame, computed in blocks to keep memory flat."""
    w = np.hanning(n).astype(np.float32)
    frames = max(0, (len(y) - n) // hop + 1)
    S = np.zeros((frames, bins), np.float32)
    for i in range(0, frames, 256):
        idx = np.arange(n)[None, :] + hop * np.arange(i, min(frames, i + 256))[:, None]
        S[i : i + 256] = np.abs(np.fft.rfft(y[idx] * w, axis=1))[:, :bins]
    return S


def _median(x, size, axis):
    pad = [(size // 2, size // 2) if i == axis else (0, 0) for i in range(x.ndim)]
    w = np.lib.stride_tricks.sliding_window_view(np.pad(x, pad, mode="edge"), size, axis=axis)
    out = np.empty(x.shape, np.float32)
    for i in range(0, len(x), 512):
        out[i : i + 512] = np.median(w[i : i + 512], axis=-1)
    return out


def _bass(y):
    """Histogram of held bass notes with the drums removed, and of the last ~4 s of them."""
    n, hop = 4096, 1024
    S = _spectrum(y, n, hop, int(400 * n / SR) + 1)
    frames = len(S)
    H = _median(S, 17, 0)  # steady in time: notes
    P = _median(S, 21, 1)  # spread in frequency: drum hits
    M = S * (H**2 / (H**2 + 4 * P**2 + 1e-12))
    lo, top = int(40 * n / SR) + 1, int(260 * n / SR)
    k = M[:, lo:top].argmax(1) + lo
    r = np.arange(frames)
    a, b, c = (np.log(M[r, k + d] + 1e-9) for d in (-1, 0, 1))
    shift = np.clip(0.5 * (a - c) / (a - 2 * b + c - 1e-12), -0.5, 0.5)
    cents = 1200 * np.log2((k + shift) * (SR / n) / C4)
    amp = M[r, k]
    keep = amp > 0.25 * np.percentile(amp, 90)
    semi = np.round(cents / 100).astype(int)
    held = np.zeros(frames, bool)
    i = 0
    while i < frames:
        j = i + 1
        while j < frames and keep[j] == keep[i] and semi[j] == semi[i]:
            j += 1
        if keep[i] and j - i >= 4:
            held[i:j] = True
        i = j
    bins = (np.mod(cents, 1200) // 10).astype(int) % NB
    hb = np.bincount(bins[held], minlength=NB).astype(float)
    tail = np.bincount(bins[held][-int(4 * SR / hop) :], minlength=NB).astype(float)
    return hb, tail


def _chroma(S, f):
    """All energy from 100 to 2000 Hz folded into one octave, per-frame compressed."""
    lo, hi = np.searchsorted(f, 100), np.searchsorted(f, 2000)
    pcs = (np.mod(1200 * np.log2(f[lo:hi] / C4), 1200) // 10).astype(int) % NB
    C = np.log1p(S[:, lo:hi] / (S[:, lo:hi].mean(1, keepdims=True) + 1e-9) * 0.2)
    total = np.zeros(NB)
    np.add.at(total, pcs, C.sum(0))
    count = np.zeros(NB)
    np.add.at(count, pcs, 1.0)
    h = _smooth(total / np.maximum(count, 1), 15)
    h -= h.min()
    return h / (h.sum() + 1e-12)


def _peaks(S, f):
    """Spectral peaks, each also counted as a harmonic of a lower note (Gomez HPCP)."""
    lo, hi = np.searchsorted(f, 80), np.searchsorted(f, 3000)
    A = S[:, lo - 1 : hi + 1]
    mid = A[:, 1:-1]
    top = mid.max(1, keepdims=True)
    fr, k = np.nonzero((mid > A[:, :-2]) & (mid >= A[:, 2:]) & (mid > 0.03 * top) & (top > 0.05 * np.median(top)))
    a, b, c = (np.log(A[fr, k + d] + 1e-9) for d in (0, 1, 2))
    shift = np.clip(0.5 * (a - c) / (a - 2 * b + c - 1e-12), -0.5, 0.5)
    fp = (lo + k + shift) * (f[1] - f[0])
    w = (A[fr, k + 1] / top[fr, 0]) ** 2
    h = np.zeros(NB)
    for n, g in ((1, 1.0), (2, 0.6), (3, 0.36), (4, 0.22)):
        cents = np.mod(1200 * np.log2(fp / n / C4), 1200)
        h += np.bincount((cents // 10).astype(int) % NB, weights=w * g, minlength=NB)
    h = _smooth(h, 12)
    return h / (h.sum() + 1e-12)


def mix_features(y: np.ndarray) -> dict:
    """y = 16 kHz mono audio, at least a few seconds long."""
    y = y.astype(np.float32)
    bass, tail = _bass(y)
    bass = _smooth(bass, 20)
    tail = _smooth(tail, 20)
    n, hop = 16384, 4096
    f = np.fft.rfftfreq(n, 1 / SR)
    S = _spectrum(y, n, hop, int(3100 * n / SR))
    return {
        "bass": bass / (bass.sum() + 1e-12),
        "bass_end": tail / (tail.max() + 1e-12),
        "chroma": _chroma(S, f),
        "hpcp": _peaks(S, f),
    }
