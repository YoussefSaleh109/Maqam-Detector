"""Find the maqam of a recording.

Steps:
1. Decode the audio to 16 kHz mono (ffmpeg).
2. Track the sung/played note every 10 ms (CREPE neural pitch tracker).
3. Keep only steady notes (no slides), fold them into one octave and count them
   in 10-cent bins: this is the "note histogram".
4. Collect the tonic cues: where phrases start and end, the held and low notes,
   and what the bass and the other instruments play (mix.py).
5. Score every maqam on every possible tonic for the whole song with a model
   trained on labelled songs (model.json), and give a probability per maqam.
6. Timeline: the song keeps that maqam unless a part really uses other notes.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from typing import Callable, Optional

import numpy as np

from .maqamat import MAQAMAT, tonic_name
from .mix import mix_features

SR = 16000
HOP = 160  # 10 ms
BIN = 10  # cents per histogram bin
NBINS = 1200 // BIN
C4 = 261.6256

CONF_MIN = 0.45  # CREPE periodicity needed to count a frame as a note
SLOPE_MAX = 25  # cents per frame: faster moves are slides, not notes
WINDOW_S = 30  # timeline window
STEP_S = 10
CHANGE_GAP = 0.15  # a part changes maqam when this much more of its singing fits another scale
CHANGE_WINDOWS = 4  # ... for this many windows in a row
SURE, LIKELY = 0.9, 0.5  # measured on songs the model never saw, see model.json "info"
MIN_VOICED = 0.12  # a window needs 12% steady notes, else it is silence/percussion

MODEL_PATH = os.path.join(os.path.dirname(__file__), "model.json")

Progress = Optional[Callable[[str, float], None]]


@dataclass
class Candidate:
    maqam: str
    name: str
    name_ar: str
    tonic: str
    tonic_cents: float
    probability: float


@dataclass
class Segment:
    start: float
    end: float
    maqam: str
    name: str
    name_ar: str
    tonic: str
    tonic_cents: float
    confidence: str


@dataclass
class Result:
    title: str
    duration: float
    maqam: str
    name: str
    name_ar: str
    tonic: str
    tonic_cents: float
    tuning_offset_cents: float
    confidence: str
    probability: float
    candidates: list = field(default_factory=list)
    timeline: list = field(default_factory=list)
    same_notes: Optional[dict] = None  # another reading that uses the very same notes

    def to_dict(self):
        return asdict(self)


# ---------------------------------------------------------------- audio

def ffmpeg_exe() -> str:
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        exe = shutil.which("ffmpeg")
        if exe:
            return exe
    raise RuntimeError("ffmpeg was not found. Run install again (it installs imageio-ffmpeg).")


def _run(cmd):
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # no black console window on Windows
    done = subprocess.run(cmd, capture_output=True, creationflags=flags)
    if done.returncode != 0:
        msg = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError("Could not read this audio file. " + (msg[-1] if msg else ""))
    return done


def load_audio(path: str) -> np.ndarray:
    out = _run([ffmpeg_exe(), "-nostdin", "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]).stdout
    return np.frombuffer(out, np.float32).copy()


def to_wav(path: str, out_path: str) -> str:
    """Copy that every player can open (YouTube gives webm/opus, which Windows cannot play)."""
    _run([ffmpeg_exe(), "-nostdin", "-v", "error", "-y", "-i", path, "-ac", "2", "-ar", "44100", out_path])
    return out_path


def download_youtube(url: str, folder: str, progress: Progress = None):
    import yt_dlp

    def hook(d):
        if progress and d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            if total:
                progress("Downloading from YouTube", 0.25 * d.get("downloaded_bytes", 0) / total)

    opts = {
        "format": "bestaudio/best",
        "outtmpl": os.path.join(folder, "%(id)s.%(ext)s"),
        "quiet": True,
        "noprogress": True,
        "noplaylist": True,
        "progress_hooks": [hook],
    }
    # YouTube needs a JavaScript runtime; the Windows exe ships deno next to the app
    deno = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "deno", "deno.exe")
    if os.path.exists(deno):
        opts["js_runtimes"] = {"deno": {"path": deno}}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        path = ydl.prepare_filename(info)
    return path, info.get("title") or url


# ---------------------------------------------------------------- notes

def track_pitch(y: np.ndarray, model: str = "tiny", progress: Progress = None, start: float = 0.25, span: float = 0.65):
    """f0 in Hz and confidence (0-1) for every 10 ms frame (CREPE tiny, see pitch.py)."""
    from . import pitch

    chunk = SR * 20
    n_frames = len(y) // HOP + 1
    f0_all, conf_all = [], []
    for i in range(0, len(y), chunk):
        seg = y[i : i + chunk]
        if len(seg) < HOP * 4:
            break
        f0, per = pitch.predict(seg, HOP, 50.0, 1100.0)
        frames = chunk // HOP if i + chunk < len(y) else len(f0)
        f0_all.append(f0[:frames])
        conf_all.append(per[:frames])
        if progress:
            progress("Finding the notes", start + span * min(1.0, (i + chunk) / len(y)))
    f0 = np.concatenate(f0_all)[:n_frames] if f0_all else np.zeros(0)
    conf = np.concatenate(conf_all)[:n_frames] if conf_all else np.zeros(0)
    # silence gate: quiet frames are not notes, whatever CREPE says
    rms = np.sqrt(np.convolve(y**2, np.ones(HOP) / HOP, mode="same")[::HOP] + 1e-12)
    rms = np.pad(rms, (0, max(0, len(conf) - len(rms))))[: len(conf)]
    conf[20 * np.log10(rms + 1e-9) < -50] = 0
    return f0, conf


def steady_notes(f0: np.ndarray, conf: np.ndarray):
    cents = 1200 * np.log2(np.maximum(f0, 1e-3) / C4)
    voiced = (conf >= CONF_MIN) & (f0 > 0)
    slope = np.abs(np.gradient(cents)) if len(cents) > 1 else np.zeros_like(cents)
    return cents, voiced & (slope < SLOPE_MAX)


# ---------------------------------------------------------------- features

def _smooth(h: np.ndarray, sigma_cents: float) -> np.ndarray:
    x = np.arange(NBINS) * BIN
    d = np.minimum(x, 1200 - x)
    k = np.exp(-0.5 * (d / sigma_cents) ** 2)
    return np.real(np.fft.ifft(np.fft.fft(h) * np.fft.fft(k)))


def _phrase_ends(cents: np.ndarray, mask: np.ndarray, voiced: np.ndarray) -> np.ndarray:
    """Histogram of the notes that end a phrase (a steady note followed by >= 0.25 s rest)."""
    h = np.zeros(NBINS)
    n = len(mask)
    i = 0
    last = None
    while i < n:
        if not mask[i]:
            i += 1
            continue
        j = i
        while j < n and mask[j]:
            j += 1
        run = j - i
        rest = 0
        k = j
        while k < n and not voiced[k] and rest < 25:
            rest += 1
            k += 1
        if run >= 15 and (rest >= 25 or k >= n):
            pc = np.mod(np.median(cents[max(i, j - 15) : j]), 1200)
            h[int(pc // BIN) % NBINS] += min(run, 200) / 100.0
            last = pc
        i = j
    if last is not None:  # the very last note counts extra
        h[int(last // BIN) % NBINS] += max(1.0, h.max())
    h = _smooth(h, 20)
    return h / (h.max() + 1e-12)


def features(f0: np.ndarray, conf: np.ndarray) -> dict:
    """Numbers the classifier reads, all per 10-cent pitch class (one octave)."""
    cents, mask = steady_notes(f0, conf)
    voiced = conf >= CONF_MIN
    pc = np.mod(cents[mask], 1200)
    h, _ = np.histogram(pc, bins=NBINS, range=(0, 1200))
    h = _smooth(h.astype(float), 12)
    h /= np.linalg.norm(h) + 1e-12
    ends = _phrase_ends(cents, mask, voiced)
    low = np.zeros(NBINS)
    v = cents[mask]
    if len(v) > 50:
        lo = v[v <= np.percentile(v, 20)]
        low, _ = np.histogram(np.mod(lo, 1200), bins=NBINS, range=(0, 1200))
        low = _smooth(low.astype(float), 15)
        low /= low.max() + 1e-12
    return {"hist": h, "ends": ends, "low": low, "voiced": float(mask.mean()), "n": int(mask.sum()),
            "offset": tuning_offset(cents, mask)}


def tuning_offset(cents: np.ndarray, mask: np.ndarray) -> float:
    """How far the recording sits from the quarter-tone grid (singers are rarely at A=440)."""
    if not mask.any():
        return 0.0
    ang = np.mod(cents[mask], 50) / 50 * 2 * np.pi
    return float(np.angle(np.mean(np.exp(1j * ang))) / (2 * np.pi) * 50)


def _corr(h, t):  # c[s] = sum_x h[x + s] * t[x]: the template placed with its tonic on bin s
    return np.real(np.fft.ifft(np.fft.fft(h) * np.conj(np.fft.fft(t))))


_HAND: dict = {}


def hand_templates(keys) -> dict:
    """The textbook scales (maqamat.py) as 10-cent curves, tonic on bin 0."""
    key = tuple(keys)
    if key not in _HAND:
        x = np.arange(NBINS) * BIN
        out = {}
        for k in keys:
            t = np.zeros(NBINS)
            for deg, w in MAQAMAT[k][2]:
                d = np.abs(x - deg * 100)
                d = np.minimum(d, 1200 - d)
                t += w * np.exp(-0.5 * (d / 22) ** 2)
            out[k] = t / np.linalg.norm(t)
        _HAND[key] = out
    return _HAND[key]


# ---------------------------------------------------------------- the song model

GHAMMAZ = {"rast": 7, "bayati": 5, "saba": 3, "hijaz": 5, "hijazkar": 7, "kurd": 5, "nahawand": 7, "ajam": 7,
           "sikah": 3.5, "nawa_athar": 7, "nikriz": 7}  # where the second jins starts, in semitones
MISS_T = 0.02  # a scale note sung less than this share of the time counts as missing


def _bell(semitones: float, sigma_cents: float = 25.0) -> np.ndarray:
    x = np.arange(NBINS) * BIN
    d = np.abs(x - (semitones * 100) % 1200)
    d = np.minimum(d, 1200 - d)
    return np.exp(-0.5 * (d / sigma_cents) ** 2)


_TONIC = _bell(0)
_DEGREES = {k: [(_bell(d), w) for d, w in MAQAMAT[k][2]] for k in MAQAMAT}
_SCALE = {k: np.clip(sum(g for g, _ in _DEGREES[k]), 0, 1) for k in MAQAMAT}


def _unit(h: np.ndarray) -> np.ndarray:
    return h / (h.sum() + 1e-12)


def _held_notes(f0: np.ndarray, conf: np.ndarray):
    """Notes held at least 0.35 s (weighted by length) and the last of them."""
    cents, mask = steady_notes(f0, conf)
    held, last = np.zeros(NBINS), np.zeros(NBINS)
    n, i, last_pc = len(mask), 0, None
    while i < n:
        if not mask[i]:
            i += 1
            continue
        j = i
        while j < n and mask[j]:
            j += 1
        if j - i >= 35 and np.ptp(cents[i:j]) < 80:
            last_pc = np.mod(np.median(cents[i:j]), 1200)
            held[int(last_pc // BIN) % NBINS] += (j - i) / 100.0
        i = j
    if last_pc is not None:
        last[int(last_pc // BIN) % NBINS] = 1.0
        last = _smooth(last, 20)
        last /= last.max() + 1e-12
    return _unit(_smooth(held, 15)), last


def _cadences(f0: np.ndarray, conf: np.ndarray):
    """Notes that start a phrase, the very last note, and the notes before long pauses."""
    cents, mask = steady_notes(f0, conf)
    voiced = conf >= CONF_MIN
    starts, final, long_ends = np.zeros(NBINS), np.zeros(NBINS), np.zeros(NBINS)
    n, i, rest_before, last = len(mask), 0, 100, None
    while i < n:
        if not mask[i]:
            rest_before += 0 if voiced[i] else 1
            i += 1
            continue
        j = i
        while j < n and mask[j]:
            j += 1
        k, rest = j, 0
        while k < n and not voiced[k] and rest < 200:
            rest += 1
            k += 1
        if j - i >= 15:
            if rest_before >= 25:
                starts[int(np.mod(np.median(cents[i : i + 15]), 1200) // BIN) % NBINS] += 1
            pc = int(np.mod(np.median(cents[max(i, j - 15) : j]), 1200) // BIN) % NBINS
            if rest >= 80 or k >= n:
                long_ends[pc] += min(rest, 200) / 100.0
            last = pc
            rest_before = 0
        i = j
    if last is not None:
        final[last] = 1
    return [_unit(_smooth(h, 20)) for h in (starts, final, long_ends)]


def profile(f0: np.ndarray, conf: np.ndarray, mix: Optional[dict] = None) -> dict:
    """Everything the model reads about a recording, or a part of it."""
    F = features(f0, conf)
    F["hold"], F["last"] = _held_notes(f0, conf)
    F["starts"], F["final"], F["cad"] = _cadences(f0, conf)
    for name in ("bass", "bass_end", "chroma", "hpcp"):
        F[name] = np.asarray(mix[name], float) if mix else np.zeros(NBINS)
    return F


def candidate_features(F: dict, keys: list, names: list) -> np.ndarray:
    """[maqam, tonic bin, feature]"""
    p = _unit(F["hist"])
    hand = hand_templates(keys)
    at_tonic = {n: _corr(p if n == "tonic" else F[n], _TONIC)
                for n in ("tonic", "hold", "bass", "chroma", "hpcp", "starts", "final", "cad")}
    out = np.zeros((len(keys), NBINS, len(names)), np.float32)
    for a, k in enumerate(keys):
        miss = sum(w * np.maximum(0.0, 1.0 - _corr(p, g) / MISS_T) for g, w in _DEGREES[k]) / sum(w for _, w in _DEGREES[k])
        cols = dict(at_tonic, hand=_corr(F["hist"], hand[k]), covered=_corr(p, _SCALE[k]), miss=miss, ends=F["ends"],
                    low=F["low"], ghammaz=_corr(p, _bell(GHAMMAZ[k])), last=F["last"], bass_end=F["bass_end"],
                    chroma_fit=_corr(F["chroma"], _SCALE[k]), hpcp_fit=_corr(F["hpcp"], _SCALE[k]))
        for d, name in enumerate(names):
            out[a, :, d] = cols[name]
    return out


def note_profiles(F: dict, channels: list) -> np.ndarray:
    """[tonic bin, channels * 24]: each histogram as quarter tones counted up from that tonic."""
    idx = (np.arange(NBINS)[None, :] + np.arange(NBINS)[:, None] - 2) % NBINS
    cols = []
    for name in channels:
        v = _unit(np.asarray(F[name], float))
        q = v[idx].reshape(NBINS, 24, NBINS // 24).sum(2)
        cols.append(q - 1 / 24 if np.any(F[name]) else np.zeros_like(q))
    return np.concatenate(cols, 1).astype(np.float32)


_MODELS: dict = {}


def load_model(path: Optional[str] = None) -> dict:
    path = path or MODEL_PATH
    if path not in _MODELS:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        for part in raw["models"]:
            for key in ("w", "b", "V", "mean", "scale"):
                part[key] = np.array(part[key], np.float32)
        _MODELS[path] = raw
    return _MODELS[path]


def score(F: dict, M: Optional[dict] = None):
    """{maqam: probability}, {maqam: tonic bin}: the average of the small models in model.json."""
    M = M or load_model()
    keys = M["keys"]
    probs, tonic_probs = np.zeros(len(keys)), np.zeros((len(keys), NBINS))
    for part in M["models"]:
        X = candidate_features(F, keys, part["scalars"])
        z = ((X - part["mean"]) / part["scale"]) @ part["w"] + part["b"][:, None]
        z = 3.0 * (z + (note_profiles(F, part["channels"]) @ part["V"].T).T)
        top = z.max(1, keepdims=True)
        e = np.exp(z - top)
        logit = (top[:, 0] + np.log(e.sum(1))) / 3.0
        p = np.exp(logit - logit.max())
        probs += p / p.sum() / len(M["models"])
        tonic_probs += e / e.sum(1, keepdims=True)
    return {k: float(v) for k, v in zip(keys, probs)}, {k: int(tonic_probs[a].argmax()) for a, k in enumerate(keys)}


def _confidence(p: float) -> str:
    if p >= SURE:
        return "sure"
    if p >= LIKELY:
        return "likely"
    return "unsure"


def _tonic(bin_: int, offset: float):
    pc = (bin_ * BIN) % 1200
    return tonic_name(pc - offset), round(float(pc), 1)


# ---------------------------------------------------------------- main

def analyze_signal(y: np.ndarray, title: str = "", model: str = "tiny", progress: Progress = None) -> Result:
    duration = len(y) / SR
    f0, conf = track_pitch(y, model=model, progress=progress, span=0.6)
    if progress:
        progress("Listening to the instruments", 0.88)
    return analyze_pitch(f0, conf, duration, title, progress, y=y)


def analyze_pitch(f0, conf, duration, title="", progress: Progress = None, y: Optional[np.ndarray] = None) -> Result:
    F = profile(f0, conf, mix_features(y) if y is not None else None)
    if F["n"] < 200:
        raise ValueError("Not enough clear melody in this audio to find a maqam.")
    if progress:
        progress("Finding the maqam", 0.94)
    probs, tonics = score(F)
    candidates = []
    for k, p in sorted(probs.items(), key=lambda kv: -kv[1])[:4]:
        name, name_ar, _ = MAQAMAT[k]
        tname, tc = _tonic(tonics[k], F["offset"])
        candidates.append(Candidate(k, name, name_ar, tname, tc, round(p, 3)))
    top = candidates[0]
    other = None
    if _confidence(top.probability) != "sure":
        notes = scale_notes(top.maqam, top.tonic_cents, F["offset"])
        other = next((c for c in candidates[1:] if c.probability >= 0.4 * top.probability
                      and same_notes(notes, scale_notes(c.maqam, c.tonic_cents, F["offset"]))), None)
    timeline = build_timeline(f0, conf, duration, F["offset"], top.maqam, tonics[top.maqam], top.probability, y)
    return Result(
        title=title,
        duration=round(duration, 2),
        maqam=top.maqam,
        name=top.name,
        name_ar=top.name_ar,
        tonic=top.tonic,
        tonic_cents=top.tonic_cents,
        tuning_offset_cents=round(F["offset"], 1),
        confidence=_confidence(top.probability),
        probability=top.probability,
        candidates=[asdict(c) for c in candidates],
        timeline=[asdict(s) for s in timeline],
        same_notes=asdict(other) if other else None,
    )


def scale_notes(maqam: str, tonic_cents: float, offset: float = 0.0) -> set:
    """The scale as a set of quarter tones (0-23, 0 = C)."""
    return {int(round((tonic_cents - offset + d * 100) / 50.0)) % 24 for d, _ in MAQAMAT[maqam][2]}


def same_notes(a: set, b: set) -> bool:
    return a <= b or b <= a


def window_fits(f0, conf, home: str, home_tonic: int, keys: list):
    """Per window: (start frame, how much larger a share of the singing another scale holds, or None for silence)."""
    fps = SR // HOP
    win, step = WINDOW_S * fps, STEP_S * fps
    near = [(home_tonic + d) % NBINS for d in range(-3, 4)]
    out = []
    for s0 in list(range(0, max(1, len(f0) - win + step), step)) or [0]:
        F = features(f0[s0 : s0 + win], conf[s0 : s0 + win])
        if F["voiced"] < MIN_VOICED or F["n"] < 150:
            out.append((s0, None))
            continue
        p = _unit(F["hist"])
        best = max(_corr(p, _SCALE[k]).max() for k in keys)
        out.append((s0, float(best - _corr(p, _SCALE[home])[near].max())))
    return out


def build_timeline(f0, conf, duration, offset, home, home_tonic, home_prob, y=None) -> list:
    """One maqam for the song; a part gets its own name only when it is sung on other notes."""
    fps = SR // HOP
    fits = window_fits(f0, conf, home, home_tonic, load_model()["keys"])
    home_set = scale_notes(home, _tonic(home_tonic, offset)[1], offset)
    labels = [None if gap is None else (home, home_tonic, home_prob) for _, gap in fits]
    i = 0
    while i < len(fits):
        j = i
        while j < len(fits) and fits[j][1] is not None and fits[j][1] > CHANGE_GAP:
            j += 1
        if j - i >= CHANGE_WINDOWS:
            a, b = fits[i][0], min(len(f0), fits[j - 1][0] + WINDOW_S * fps)
            part = profile(f0[a:b], conf[a:b], mix_features(y[a * HOP : b * HOP]) if y is not None else None)
            probs, tonics = score(part)
            key = max(probs, key=probs.get)
            if not same_notes(scale_notes(key, _tonic(tonics[key], offset)[1], offset), home_set):
                labels[i:j] = [(key, tonics[key], probs[key])] * (j - i)
        i = max(j, i + 1)

    segs = []  # [label, start s, end s]
    for t, label in enumerate(labels):
        middle = fits[t][0] / fps + WINDOW_S / 2
        a = 0.0 if t == 0 else middle - STEP_S / 2
        b = duration if t == len(labels) - 1 else middle + STEP_S / 2
        if segs and segs[-1][0] == label:
            segs[-1][2] = b
        else:
            segs.append([label, a, b])

    out = []
    for label, a, b in segs:
        key = name = name_ar = tname = conf_ = ""
        tc = 0.0
        if label:
            key, tonic, p = label
            name, name_ar, _ = MAQAMAT[key]
            tname, tc = _tonic(tonic, offset)
            conf_ = _confidence(p)
        out.append(Segment(round(max(0.0, a), 2), round(min(duration, b), 2), key, name, name_ar, tname, tc, conf_))
    return out


def analyze(source: str, workdir: str, model: str = "tiny", progress: Progress = None):
    """source = file path or YouTube link. Returns (Result, playable wav path)."""
    title = os.path.splitext(os.path.basename(source))[0]
    path = source
    if not source.startswith(("http://", "https://")):
        path = os.path.abspath(source)
        if not os.path.isfile(path):
            raise FileNotFoundError(f"File not found: {path}")
    else:
        if progress:
            progress("Downloading from YouTube", 0.0)
        path, title = download_youtube(source, workdir, progress)
    if progress:
        progress("Reading the audio", 0.25)
    y = load_audio(path)
    if len(y) < SR * 5:
        raise ValueError("The audio is shorter than 5 seconds.")
    wav = to_wav(path, os.path.join(workdir, "playback.wav"))
    result = analyze_signal(y, title=title, model=model, progress=progress)
    if progress:
        progress("Done", 1.0)
    return result, wav
