"""The songs you already analyzed, and your corrections. Everything stays on this computer.

history.json     the list in the sidebar (result, waveform, your answer)
audio/<id>.mp3   a copy of each song, so it plays again without analyzing
corrections.csv  one row each time you answer "Is it right?": the material for training a better model
"""
import csv
import json
import os
import time
import uuid

KEEP = 60  # songs without a correction beyond this are dropped, oldest first
CSV_HEAD = ["id", "title", "maqam", "app_maqam", "app_tonic", "app_probability", "source", "audio", "answered"]


class Library:
    def __init__(self, folder: str):
        self.folder = folder
        self.audio_dir = os.path.join(folder, "audio")
        os.makedirs(self.audio_dir, exist_ok=True)
        self.path = os.path.join(folder, "history.json")
        self.corrections = os.path.join(folder, "corrections.csv")
        try:
            with open(self.path, encoding="utf-8") as f:
                self.songs = [s for s in json.load(f) if "result" in s]
        except (OSError, ValueError):
            self.songs = []  # first run, or a damaged file: start an empty list

    def new_id(self) -> str:
        return uuid.uuid4().hex[:12]

    def audio_path(self, song_id: str) -> str:
        return os.path.join(self.audio_dir, song_id + ".mp3")

    def get(self, song_id: str):
        return next((s for s in self.songs if s["id"] == song_id), None)

    def add(self, song_id: str, source: str, result: dict, peaks: list) -> dict:
        """Newest first. Analyzing the same source again replaces the old entry and keeps your answer."""
        old = next((s for s in self.songs if s["source"] == source), None)
        song = {"id": song_id, "source": source, "added": int(time.time()), "result": result, "peaks": peaks,
                "said": old.get("said") if old else None}
        if old:
            self._drop(old)
        self.songs.insert(0, song)
        plain = [s for s in self.songs if not s.get("said")]
        for extra in plain[KEEP:]:
            self._drop(extra)
        self.save()
        return song

    def remove(self, song_id: str):
        song = self.get(song_id)
        if song:
            self._drop(song)
            self.save()

    def answer(self, song_id: str, maqam: str):
        song = self.get(song_id)
        if not song:
            return
        song["said"] = maqam
        self.save()
        r = song["result"]
        new = not os.path.exists(self.corrections)
        with open(self.corrections, "a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:
            w = csv.writer(f)
            if new:
                w.writerow(CSV_HEAD)
            w.writerow([song_id, r["title"], maqam, r["maqam"], r["tonic"], r["probability"], song["source"],
                        self.audio_path(song_id), time.strftime("%Y-%m-%d %H:%M")])

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.songs, f, ensure_ascii=False)
        os.replace(tmp, self.path)

    def _drop(self, song):
        self.songs.remove(song)
        # a corrected song keeps its audio: corrections.csv points to it
        if not song.get("said"):
            try:
                os.remove(self.audio_path(song["id"]))
            except OSError:
                pass
