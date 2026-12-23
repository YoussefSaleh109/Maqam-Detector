"""Maqam Detector - desktop app.

Drop a song, open an audio file or paste a YouTube link: the app finds the maqam and its
tonic, shows the other readings, and plays the song with the maqam on a piano.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile

import numpy as np
from PySide6.QtCore import QObject, QStandardPaths, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QIcon, QKeySequence, QShortcut
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from maqam_detector import engine, ui
from maqam_detector.library import Library
from maqam_detector.maqamat import MAQAMAT, NOTE_NAMES

FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(engine.__file__)), "fonts")
AUDIO_FILTER = "Audio/Video (*.mp3 *.wav *.m4a *.flac *.ogg *.opus *.webm *.mp4 *.aac *.wma);;All files (*)"
PEAKS = 400


# ---------------------------------------------------------------- worker

def waveform(path: str) -> list:
    """Loudness of the song in PEAKS slices, 0-1."""
    y = engine.load_audio(path)
    if not len(y):
        return []
    rms = np.array([np.sqrt(np.mean(c**2)) if len(c) else 0.0 for c in np.array_split(y, PEAKS)])
    top = np.percentile(rms, 98) or 1.0
    return [round(float(v), 3) for v in np.minimum(1.0, rms / top)]


class Worker(QObject):
    progress = Signal(str, float)
    finished = Signal(object, str, object)
    failed = Signal(str)

    def __init__(self, source: str, workdir: str, keep_as: str):
        super().__init__()
        self.source, self.workdir, self.keep_as = source, workdir, keep_as

    def run(self):
        try:
            # the model was trained on CREPE "tiny" pitch
            result, wav = engine.analyze(self.source, self.workdir, model="tiny",
                                         progress=lambda s, p: self.progress.emit(s, p))
            peaks = waveform(wav)
            try:  # the copy for the song list; without it the song still plays now
                engine._run([engine.ffmpeg_exe(), "-nostdin", "-v", "error", "-y", "-i", wav, "-b:a", "128k", self.keep_as])
            except Exception:
                pass
            self.finished.emit(result.to_dict(), wav, peaks)
        except Exception as e:  # shown to the user
            self.failed.emit(str(e) or e.__class__.__name__)


# ---------------------------------------------------------------- helpers

def _cents_of(tonic: str) -> float:
    base = tonic.split()[0]
    c = NOTE_NAMES.index(base) * 100 if base in NOTE_NAMES else 0
    if "half-flat" in tonic:
        c -= 50
    elif "half-sharp" in tonic:
        c += 50
    return c % 1200


def card(margins=(20, 16, 20, 16), spacing=10):
    f = QFrame()
    f.setObjectName("card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    return f, lay


def label(text: str, name: str = "") -> QLabel:
    w = QLabel(text)
    if name:
        w.setObjectName(name)
    return w


def button(text: str, on_click, name: str = "") -> QPushButton:
    w = QPushButton(text)
    if name:
        w.setObjectName(name)
    w.setCursor(Qt.PointingHandCursor)
    w.setAutoDefault(True)
    if on_click:
        w.clicked.connect(lambda _=False: on_click())
    return w


def link_field(on_submit, placeholder: str) -> QLineEdit:
    w = QLineEdit()
    w.setPlaceholderText(placeholder)
    w.setAccessibleName("YouTube link")
    w.setAcceptDrops(False)  # drops go to the window
    w.returnPressed.connect(on_submit)
    return w


# ---------------------------------------------------------------- window

class MainWindow(QMainWindow):
    def __init__(self, data_dir: str = ""):
        super().__init__()
        self.setWindowTitle("Maqam Detector")
        self.setAcceptDrops(True)
        self.library = Library(data_dir or QStandardPaths.writableLocation(QStandardPaths.AppDataLocation))
        self.song = None  # the entry on screen
        self.thread = None
        self.pending = None  # (song id, source) being analyzed
        self.workdirs = []
        self.segment = -1

        root = ui.Backdrop()
        self.setCentralWidget(root)
        lay = QHBoxLayout(root)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self._sidebar())
        self.pages = QStackedWidget()
        self.start_page = self._start_page()
        self.busy_page = self._busy_page()
        self.result_page = self._result_page()
        for page in (self.start_page, self.busy_page, self.result_page):
            self.pages.addWidget(page)
        lay.addWidget(self.pages, 1)

        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)
        self.player.positionChanged.connect(self.on_position)
        self.player.playbackStateChanged.connect(self.on_state)
        QShortcut(QKeySequence(Qt.Key_Space), self, activated=self.toggle_play)

        self.setStyleSheet(ui.STYLE)
        screen = QApplication.primaryScreen().availableGeometry()
        self.setMinimumSize(min(900, screen.width()), min(560, screen.height()))
        self.resize(min(1120, screen.width()), min(800, screen.height() - 40))
        self.fill_list()
        self.new_song()

    # ------------------------------------------------ layout
    def _sidebar(self):
        side = QFrame()
        side.setObjectName("side")
        side.setFixedWidth(220)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(14, 18, 14, 14)
        lay.setSpacing(10)
        lay.addWidget(ui.Logo())
        self.new_btn = button("+  New song", self.new_song, "primary")
        lay.addWidget(self.new_btn)
        lay.addSpacing(8)
        lay.addWidget(label("YOUR SONGS", "caps"))
        self.list = QListWidget()
        self.list.setItemDelegate(ui.SongDelegate(self.list))
        self.list.setMouseTracking(True)
        self.list.setCursor(Qt.PointingHandCursor)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.list_menu)
        self.list.itemClicked.connect(lambda item: self.open_song(item.data(Qt.UserRole)))
        self.list.itemActivated.connect(lambda item: self.open_song(item.data(Qt.UserRole)))
        self.list.setAccessibleName("Your songs")
        lay.addWidget(self.list, 1)
        self.empty_list = label("Songs you analyze appear here.", "muted")
        self.empty_list.setWordWrap(True)
        lay.addWidget(self.empty_list, 1, Qt.AlignTop)
        return side

    def _start_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(40, 32, 40, 32)
        self.drop = ui.DropZone()
        self.drop.setFixedSize(600, 400)
        box = QVBoxLayout(self.drop)
        box.setContentsMargins(40, 32, 40, 32)
        box.setSpacing(14)
        box.addStretch(1)
        head = label("Drop a song here", "h1")
        head.setAlignment(Qt.AlignCenter)
        sub = label("I will tell you its maqam and home note.", "muted")
        sub.setAlignment(Qt.AlignCenter)
        box.addWidget(head)
        box.addWidget(sub)
        box.addSpacing(8)
        self.open_btn = button("Open audio file…", self.open_file, "primary")
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self.open_btn)
        row.addStretch(1)
        box.addLayout(row)
        box.addSpacing(8)
        self.link = link_field(lambda: self.analyze_link(self.link), "Or paste a YouTube link")
        go = button("Analyze", lambda: self.analyze_link(self.link))
        row = QHBoxLayout()
        row.addWidget(self.link, 1)
        row.addWidget(go)
        box.addLayout(row)
        self.error = label("", "error")
        self.error.setWordWrap(True)
        self.error.hide()
        box.addWidget(self.error)
        box.addStretch(1)
        lay.addWidget(self.drop, 0, Qt.AlignCenter)
        return page

    def _busy_page(self):
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.addStretch(1)
        self.busy_title = ui.Elided(18, ui.QFont.Bold, align=Qt.AlignHCenter)
        self.busy_title.setFixedWidth(360)
        lay.addWidget(self.busy_title, 0, Qt.AlignHCenter)
        self.steps = ui.Steps()
        lay.addWidget(self.steps, 0, Qt.AlignHCenter)
        lay.addStretch(1)
        return page

    def _result_page(self):
        page = QWidget()
        lay = self.result_layout = QVBoxLayout(page)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(0)
        self.title = ui.Elided(21, ui.QFont.Bold)
        self.subtitle = ui.Elided(13, color=ui.MUTED)
        titles.addWidget(self.title)
        titles.addWidget(self.subtitle)
        head.addLayout(titles, 1)
        self.link2 = link_field(lambda: self.analyze_link(self.link2), "Paste a link or drop a file")
        self.link2.setFixedWidth(250)
        head.addWidget(self.link2)
        head.addWidget(button("Open file", self.open_file))
        lay.addLayout(head)

        top = QHBoxLayout()
        top.setSpacing(16)
        answer, al = card((16, 16, 16, 10), 4)
        answer.setFixedWidth(290)
        self.ring = ui.Ring()
        al.addWidget(self.ring, 1)
        self.sureness = label("")
        self.sureness.setAlignment(Qt.AlignCenter)
        al.addWidget(self.sureness)
        self.hear_btn = button("▶  Hear this scale", self.hear_scale, "link")
        al.addWidget(self.hear_btn)
        top.addWidget(answer)

        could, cl = card((14, 14, 14, 12), 8)
        h = label("What it could be", "h2")
        h.setContentsMargins(10, 0, 0, 0)
        cl.addWidget(h)
        self.candidates = ui.Candidates()
        self.candidates.picked.connect(self.pick_candidate)
        cl.addWidget(self.candidates)
        cl.addStretch(1)
        ask = QHBoxLayout()
        ask.setContentsMargins(10, 0, 0, 0)
        self.ask_lbl = label("Is it right?", "muted")
        ask.addWidget(self.ask_lbl, 1)
        self.yes_btn = button("Yes", lambda: self.answer(self.song["result"]["maqam"]))
        self.no_btn = button("No, it is…  ▾", None)
        menu = QMenu(self)
        for key, (name, name_ar, _) in MAQAMAT.items():
            menu.addAction(f"{name}   {name_ar}", lambda k=key: self.answer(k))
        self.no_btn.setMenu(menu)
        ask.addWidget(self.yes_btn)
        ask.addWidget(self.no_btn)
        cl.addLayout(ask)
        top.addWidget(could, 1)
        lay.addLayout(top, 3)

        player, pl = card((16, 10, 18, 10), 6)
        row = QHBoxLayout()
        row.setSpacing(14)
        self.play_btn = ui.PlayButton()
        self.play_btn.clicked.connect(self.toggle_play)
        row.addWidget(self.play_btn)
        self.wave = ui.Waveform()
        self.wave.seek.connect(self.seek)
        row.addWidget(self.wave, 1)
        self.time_lbl = label("0:00 / 0:00", "muted")
        row.addWidget(self.time_lbl)
        pl.addLayout(row)
        self.parts = QHBoxLayout()  # only filled when a part of the song has another maqam
        self.parts.setContentsMargins(62, 0, 0, 0)
        pl.addLayout(self.parts)
        lay.addWidget(player)

        keys, kl = card((14, 10, 14, 14), 8)
        self.piano_cap = ui.Elided(12, color=ui.MUTED)
        kl.addWidget(self.piano_cap)
        self.piano = ui.Piano()
        self.piano.scale_done.connect(lambda: self.hear_btn.setText("▶  Hear this scale"))
        kl.addWidget(self.piano, 1)
        lay.addWidget(keys, 2)

        scroll = QScrollArea()  # small screens: scroll instead of squashing
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(page)
        return scroll

    def resizeEvent(self, e):
        compact = self.height() < 720  # small or zoomed screens: tighter, so the piano stays visible
        self.candidates.set_row(38 if compact else 48)
        self.result_layout.setContentsMargins(*((20, 12, 20, 12) if compact else (24, 20, 24, 20)))
        self.result_layout.setSpacing(10 if compact else 14)
        super().resizeEvent(e)

    # ------------------------------------------------ song list
    def fill_list(self):
        self.list.clear()
        for song in self.library.songs:
            r = song["result"]
            key = song.get("said") or r["maqam"]
            item = QListWidgetItem()
            item.setData(Qt.UserRole, song["id"])
            item.setData(Qt.UserRole + 1, (r["title"], key, MAQAMAT[key][0]))
            item.setData(Qt.AccessibleTextRole, f"{r['title']}, {MAQAMAT[key][0]}")
            item.setToolTip(r["title"])
            self.list.addItem(item)
            if self.song and song["id"] == self.song["id"]:
                self.list.setCurrentItem(item)
        self.list.setVisible(bool(self.library.songs))
        self.empty_list.setVisible(not self.library.songs)

    def list_menu(self, pos):
        item = self.list.itemAt(pos)
        if not item or self.pending:
            return
        menu = QMenu(self)
        song_id = item.data(Qt.UserRole)
        menu.addAction("Remove from the list", lambda: self.remove_song(song_id))
        menu.exec(self.list.viewport().mapToGlobal(pos))

    def remove_song(self, song_id):
        if self.song and self.song["id"] == song_id:
            self.new_song()
        self.library.remove(song_id)
        self.fill_list()

    # ------------------------------------------------ actions
    def stop_sound(self):
        self.player.stop()
        self.player.setSource(QUrl())
        self.piano.stop_scale()

    def new_song(self):
        if self.pending:
            return
        self.stop_sound()
        self.song = None
        self.list.clearSelection()
        self.link.clear()
        self.error.hide()
        self.pages.setCurrentWidget(self.start_page)
        self.open_btn.setFocus()

    def analyze_link(self, field):
        url = field.text().strip()
        if not url.startswith(("http://", "https://")):
            self.show_error("Paste a full YouTube link (it starts with https://), or open an audio file.")
            return
        field.clear()
        self.start(url)

    def open_file(self):
        if self.pending:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open audio", "", AUDIO_FILTER)
        if path:
            self.start(path)

    def dragEnterEvent(self, e):
        if not self.pending and (e.mimeData().hasUrls() or e.mimeData().text().startswith("http")):
            e.acceptProposedAction()
            self.drop.set_active(True)

    def dragLeaveEvent(self, _):
        self.drop.set_active(False)

    def dropEvent(self, e):
        self.drop.set_active(False)
        urls = e.mimeData().urls()
        source = (urls[0].toLocalFile() or urls[0].toString()) if urls else e.mimeData().text().strip()
        if source and not self.pending:
            e.acceptProposedAction()
            self.start(source)

    def start(self, source):
        if self.pending:
            return
        self.stop_sound()
        self.song = None
        self.pending = (self.library.new_id(), source)
        self.set_busy(True)
        from_link = source.startswith(("http://", "https://"))
        self.busy_title.setText("YouTube link" if from_link else os.path.basename(source))
        self.steps.start(from_link)
        self.pages.setCurrentWidget(self.busy_page)
        workdir = tempfile.mkdtemp(prefix="maqam-")
        self.workdirs.append(workdir)
        self.thread = QThread(self)
        self.worker = Worker(source, workdir, self.library.audio_path(self.pending[0]))
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.run)
        self.worker.progress.connect(self.steps.set_progress)
        self.worker.finished.connect(self.on_done)
        self.worker.failed.connect(self.on_failed)
        self.worker.finished.connect(self.thread.quit)
        self.worker.failed.connect(self.thread.quit)
        self.thread.start()

    def set_busy(self, busy):
        for w in (self.new_btn, self.list):
            w.setEnabled(not busy)

    def show_error(self, msg):
        self.stop_sound()
        self.song = None
        self.list.clearSelection()
        self.error.setText(msg)
        self.error.show()
        self.pages.setCurrentWidget(self.start_page)

    def on_failed(self, msg):
        self.pending = None
        self.set_busy(False)
        self.show_error("Could not analyze this song. " + msg)

    def on_done(self, result, wav, peaks):
        song_id, source = self.pending
        self.pending = None
        self.set_busy(False)
        self.song = self.library.add(song_id, source, result, peaks)
        self.fill_list()
        self.show_song(wav)

    def open_song(self, song_id):
        if self.pending or (self.song and self.song["id"] == song_id):
            return
        song = self.library.get(song_id)
        if not song:
            return
        self.stop_sound()
        self.song = song
        kept = self.library.audio_path(song_id)
        self.show_song(kept if os.path.exists(kept) else "")

    def show_song(self, audio: str):
        r = self.song["result"]
        source = self.song["source"]
        origin = "from YouTube" if source.startswith("http") else os.path.basename(source)
        self.title.setText(r["title"])
        self.subtitle.setText(f"{ui.fmt_time(r['duration'])}  ·  {origin}")
        self.link2.clear()

        same = r["same_notes"]
        items = [(c["name"], c["name_ar"], ui.pretty(c["tonic"]), c["probability"], ui.COLORS[c["maqam"]],
                  "same notes" if same and c["maqam"] == same["maqam"] else "") for c in r["candidates"]]
        self.candidates.set_data(items)
        self.wave.set_data(self.song["peaks"], r["timeline"], r["duration"])
        self.fill_parts()
        self.segment = -1
        self.shown = r["candidates"][0]
        self.show_reading(0)
        self.show_answer()

        self.player.setSource(QUrl.fromLocalFile(audio) if audio else QUrl())
        self.play_btn.setEnabled(bool(audio))
        self.time_lbl.setText(f"0:00 / {ui.fmt_time(r['duration'])}" if audio else "Audio copy not found")
        self.pages.setCurrentWidget(self.result_page)

    def show_reading(self, i):
        """Ring, confidence line and piano for reading number i (0 = the answer)."""
        r = self.song["result"]
        c = r["candidates"][i]
        self.shown = c
        self.piano.stop_scale()
        tonic = ui.pretty(c["tonic"])
        self.ring.set_data(c["name_ar"], f"{c['name']} on {tonic}", c["probability"], ui.COLORS[c["maqam"]])
        conf = r["confidence"]
        if i == 0:
            text, color = f"{ui.CONFIDENCE_TEXT[conf]} · {int(c['probability'] * 100)}%", ui.CONFIDENCE_COLOR[conf]
            if r["same_notes"]:
                s = r["same_notes"]
                self.sureness.setToolTip(f"{s['name']} on {ui.pretty(s['tonic'])} uses the very same notes. Listen to both.")
            else:
                self.sureness.setToolTip("")
        else:
            text, color = f"Another reading · {int(c['probability'] * 100)}%", ui.MUTED
            self.sureness.setToolTip("")
        self.sureness.setText(text)
        self.sureness.setStyleSheet(f"color: {color}; font-weight: 600;")
        self.show_piano(c["maqam"], c["tonic"])

    def show_piano(self, maqam, tonic):
        self.piano.show_scale(maqam, _cents_of(tonic))
        note = "  ·  ½♭ = quarter tone, a bit lower" if self.piano.quarter else ""
        self.piano_cap.setText(f"Notes of {MAQAMAT[maqam][0]} on {ui.pretty(tonic)}  ·  ● = home note{note}  ·  "
                               "click a key to hear it")

    def pick_candidate(self, i):
        self.show_reading(i)

    def hear_scale(self):
        if self.piano.playing_scale:
            self.piano.stop_scale()
            return
        self.player.pause()
        c = self.shown
        self.show_piano(c["maqam"], c["tonic"])
        self.piano.play_scale(c["maqam"], c["tonic_cents"], _cents_of(c["tonic"]))
        self.hear_btn.setText("■  Stop")

    def answer(self, maqam):
        self.library.answer(self.song["id"], maqam)
        self.fill_list()
        self.show_answer()

    def show_answer(self):
        said = self.song.get("said")
        if said:
            self.ask_lbl.setText(f"You said: {MAQAMAT[said][0]}. Saved.")
            self.ask_lbl.setToolTip(f"Saved in {self.library.corrections}")
        else:
            self.ask_lbl.setText("Is it right?")
            self.ask_lbl.setToolTip("")

    # ------------------------------------------------ playback
    def fill_parts(self):
        while self.parts.count():
            item = self.parts.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.part_buttons = {}
        segs = self.song["result"]["timeline"]
        if len({(s["maqam"], s["tonic"]) for s in segs if s["maqam"]}) < 2:
            return
        for i, s in enumerate(segs):
            if not s["maqam"]:
                continue
            b = button(f"{ui.fmt_time(s['start'])}  {s['name']} on {ui.pretty(s['tonic'])}",
                       lambda t=s["start"]: self.seek(t), "chip")
            b.setCheckable(True)
            self.parts.addWidget(b)
            self.part_buttons[i] = b
        self.parts.addStretch(1)

    def toggle_play(self):
        if not self.song or not self.play_btn.isEnabled() or self.pages.currentWidget() != self.result_page:
            return
        if self.player.playbackState() == QMediaPlayer.PlayingState:
            self.player.pause()
        else:
            self.piano.stop_scale()
            self.player.play()

    def on_state(self, state):
        self.play_btn.set_playing(state == QMediaPlayer.PlayingState)

    def seek(self, seconds):
        self.player.setPosition(int(seconds * 1000))
        self.on_position(int(seconds * 1000))

    def on_position(self, ms):
        if not self.song:
            return
        t = ms / 1000
        r = self.song["result"]
        self.wave.set_position(t)
        if self.play_btn.isEnabled():
            self.time_lbl.setText(f"{ui.fmt_time(t)} / {ui.fmt_time(r['duration'])}")
        segs = r["timeline"]
        i = next((k for k, s in enumerate(segs) if s["start"] <= t < s["end"]), len(segs) - 1)
        for k, b in self.part_buttons.items():
            b.setChecked(k == i)
        if i == self.segment or i < 0:
            return
        first = self.segment < 0
        self.segment = i
        s = segs[i]
        # the piano follows the song only when a part has its own maqam
        if self.part_buttons and s["maqam"] and not (first and ms == 0):
            self.show_piano(s["maqam"], s["tonic"])

    def closeEvent(self, e):
        self.stop_sound()
        for d in self.workdirs + [self.piano.sound_dir]:
            shutil.rmtree(d, ignore_errors=True)
        if self.thread and self.thread.isRunning():
            os._exit(0)  # an analysis cannot be interrupted; do not wait for it
        super().closeEvent(e)


def self_check(source: str, out: str):
    """Maqam Detector.exe --check <audio> <result.json>: analyse without a window (used to test builds)."""
    import json

    try:
        result, _ = engine.analyze(source, tempfile.mkdtemp(prefix="maqam_"))
        data = {"ok": True, "maqam": result.name, "tonic": result.tonic, "probability": result.probability,
                "timeline": [(round(s["start"]), s["name"]) for s in result.timeline]}
    except Exception as e:
        data = {"ok": False, "error": repr(e)}
    with open(out, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


def main():
    if len(sys.argv) == 4 and sys.argv[1] == "--check":
        return self_check(sys.argv[2], sys.argv[3])
    app = QApplication(sys.argv)
    app.setApplicationName("Maqam Detector")
    app.setStyle("Fusion")
    ui.load_fonts(FONT_DIR)
    icon = os.path.join(os.path.dirname(FONT_DIR), "icon.ico")
    if os.path.exists(icon):
        app.setWindowIcon(QIcon(icon))
    w = MainWindow()
    w.show()
    if len(sys.argv) > 1:
        QTimer.singleShot(200, lambda: w.start(sys.argv[1]))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
