"""Train model.json on labelled songs (songs.csv).

python training/train_songs.py <cache dir> [--audio <folder with <id>.m4a/mp3 files>] [--out maqam_detector/model.json]

The cache holds one <id>.npz per song: the pitch track and the instrument profiles. Missing ones
are made from --audio. The audio itself is not in this repo; songs.csv has the link of every song.

The reported accuracy is measured on artists the model did not see while learning (10 folds).
Needs: pip install torch scikit-learn
"""
import argparse
import csv
import glob
import json
import os
import sys

import numpy as np
import torch
from sklearn.model_selection import GroupKFold

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from maqam_detector import engine as E  # noqa: E402
from maqam_detector.mix import mix_features  # noqa: E402

KEYS = ["ajam", "bayati", "hijaz", "hijazkar", "kurd", "nahawand", "rast", "saba", "sikah", "nawa_athar", "nikriz"]
MIX = ["bass", "bass_end", "chroma", "hpcp"]

NOTES = ["hist", "ends", "low", "hold", "bass", "chroma", "hpcp"]
CUES = ["hand", "covered", "miss", "tonic", "ends", "low", "ghammaz", "hold", "last", "bass", "bass_end",
        "chroma", "chroma_fit", "hpcp", "hpcp_fit"]
# The shipped answer is the average of these two
PARTS = [
    {"scalars": CUES, "channels": NOTES, "profile_l2": 0.01},
    {"scalars": CUES + ["starts", "final", "cad"], "channels": NOTES + ["starts", "final", "cad"], "profile_l2": 0.03},
]
# Starting weights: what a musician would expect to matter
INIT = {"hand": 2.0, "covered": 0.5, "miss": -0.5, "tonic": 0.5, "ends": 0.3, "low": 0.2, "ghammaz": 0.3, "hold": 0.3,
        "last": 0.2, "bass": 0.2, "bass_end": 0.1, "chroma": 0.2, "chroma_fit": 0.3, "hpcp": 0.3, "hpcp_fit": 0.3,
        "starts": 0.2, "final": 0.3, "cad": 0.3}


def recording(path: str, audio: dict, key: str):
    if not os.path.exists(path):
        if key not in audio:
            return None
        y = E.load_audio(audio[key])
        f0, conf = E.track_pitch(y)
        np.savez(path, f0=f0, conf=conf, **mix_features(y))
    z = np.load(path)
    return E.profile(z["f0"].astype(float), z["conf"].astype(float), {n: z[n] for n in MIX})


def load_songs(cache: str, audio_dir: str):
    audio = {os.path.splitext(os.path.basename(p))[0]: p for p in glob.glob(os.path.join(audio_dir, "*"))} if audio_dir else {}
    songs = []
    with open(os.path.join(HERE, "songs.csv"), encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row["maqam"] not in KEYS:
                continue
            F = recording(os.path.join(cache, row["id"] + ".npz"), audio, row["id"])
            if F is not None and F["n"] >= 200:
                songs.append((row, F))
    return songs


def arrays(songs, part):
    S = np.array([E.candidate_features(F, KEYS, part["scalars"]) for _, F in songs])  # [song, maqam, tonic, cue]
    R = np.array([E.note_profiles(F, part["channels"]) for _, F in songs])  # [song, tonic, note]
    return S, R


def fit(S, R, y, part, epochs=300, lr=0.05):
    """score(maqam, tonic) = shared weights . cues + weights of that maqam . notes seen from that tonic."""
    flat = S.reshape(-1, S.shape[-1])
    mean, scale = flat.mean(0), flat.std(0) + 1e-6
    St = torch.tensor((S - mean) / scale, dtype=torch.float32)
    Rt, yt = torch.tensor(R), torch.tensor(y)
    count = np.bincount(y, minlength=len(KEYS)) + 1e-9
    weight = torch.tensor((count.mean() / count[y]) ** 0.5, dtype=torch.float32)  # rare maqamat weigh more
    w = torch.tensor([INIT[n] for n in part["scalars"]], dtype=torch.float32, requires_grad=True)
    b = torch.zeros(len(KEYS), requires_grad=True)
    V = torch.zeros(len(KEYS), R.shape[-1], requires_grad=True)
    opt = torch.optim.Adam([w, b, V], lr=lr)
    for _ in range(epochs):
        opt.zero_grad()
        z = torch.einsum("nksd,d->nks", St, w) + b[None, :, None] + torch.einsum("nsc,kc->nks", Rt, V)
        logit = torch.logsumexp(3.0 * z, dim=2) / 3.0  # the tonic is not labelled: any of them may explain the song
        loss = (torch.nn.functional.cross_entropy(logit, yt, reduction="none") * weight).sum() / weight.sum()
        loss = loss + 1e-3 * (w**2).sum() + 1e-2 * (b**2).sum() + part["profile_l2"] * (V**2).sum()
        loss.backward()
        opt.step()
    return {"w": w.detach().numpy(), "b": b.detach().numpy(), "V": V.detach().numpy(), "mean": mean, "scale": scale}


def model_dict(fitted, info=None):
    models = []
    for part, W in zip(PARTS, fitted):
        entry = {"scalars": part["scalars"], "channels": part["channels"]}
        entry.update({k: np.round(v.astype(float), 6) for k, v in W.items()})
        models.append(entry)
    return {"keys": KEYS, "models": models, "info": info or {}}


def cross_validate(songs, data, y, groups):
    """Probability per maqam for every song, each scored by a model that never saw its artist."""
    out = np.zeros((len(y), len(KEYS)))
    for tr, te in GroupKFold(10).split(y, y, groups):
        M = model_dict([fit(S[tr], R[tr], y[tr], part) for part, (S, R) in zip(PARTS, data)])
        for m in M["models"]:
            for k in ("w", "b", "V", "mean", "scale"):
                m[k] = m[k].astype(np.float32)
        for i in te:
            probs, _ = E.score(songs[i][1], M)
            out[i] = [probs[k] for k in KEYS]
    return out


def report(songs, p, y):
    order = np.argsort(-p, 1)
    first = order[:, 0] == y
    two = (order[:, :2] == y[:, None]).any(1)
    full = np.array([r["type"] == "song" and not r["note"].startswith("tier A") for r, _ in songs])
    info = {
        "songs": len(y),
        "first_name_right": round(float(first.mean()), 3),
        "one_of_first_two_right": round(float(two.mean()), 3),
        "full_songs": int(full.sum()),
        "full_first_name_right": round(float(first[full].mean()), 3) if full.any() else None,
        "full_one_of_first_two_right": round(float(two[full].mean()), 3) if full.any() else None,
        "by_probability": [],
        "by_maqam": {KEYS[k]: [int(first[y == k].sum()), int((y == k).sum())] for k in range(len(KEYS))},
    }
    for t in (E.LIKELY, 0.85, E.SURE):
        m = p.max(1) >= t
        if m.any():
            info["by_probability"].append({"at_least": t, "songs": int(m.sum()), "first_name_right": round(float(first[m].mean()), 3),
                                           "one_of_first_two_right": round(float(two[m].mean()), 3)})
    return info


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cache")
    ap.add_argument("--audio", default="")
    ap.add_argument("--out", default=E.MODEL_PATH)
    a = ap.parse_args()
    torch.set_num_threads(4)
    os.makedirs(a.cache, exist_ok=True)
    songs = load_songs(a.cache, a.audio)
    y = np.array([KEYS.index(r["maqam"]) for r, _ in songs])
    groups = np.array([r["artist"] or r["id"] for r, _ in songs])
    data = [arrays(songs, part) for part in PARTS]
    print("songs", len(y), "artists", len(set(groups)), flush=True)
    info = report(songs, cross_validate(songs, data, y, groups), y)
    print(json.dumps(info, indent=1), flush=True)
    M = model_dict([fit(S, R, y, part) for part, (S, R) in zip(PARTS, data)], info)
    for m in M["models"]:
        for k in ("w", "b", "V", "mean", "scale"):
            m[k] = np.round(m[k], 6).tolist()
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(M, f, separators=(",", ":"))
    print("written", a.out, os.path.getsize(a.out), "bytes")


if __name__ == "__main__":
    main()
