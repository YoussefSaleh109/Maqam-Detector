"""The look of the app ("neon night"): colours, style sheet and the widgets that paint themselves."""
from __future__ import annotations

import os
import tempfile
import wave

import numpy as np
from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QFontDatabase, QFontMetrics, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPolygonF, QRadialGradient)
from PySide6.QtMultimedia import QSoundEffect
from PySide6.QtWidgets import QAbstractButton, QFrame, QSizePolicy, QStyle, QStyledItemDelegate, QWidget

from .maqamat import MAQAMAT

BG = "#0c0b1f"
SIDE = "#151327"
PANEL = "#141130"
TEXT = "#f3f2ff"
MUTED = "#9d99c6"
CYAN = "#22d3ee"
PURPLE = "#a855f7"
PINK = "#e879f9"
AMBER = "#fbbf24"
GREEN = "#34d399"
KEY = "#2a2750"

COLORS = {
    "rast": "#fb923c",
    "bayati": "#e879f9",
    "saba": "#a78bfa",
    "hijaz": "#fb7185",
    "hijazkar": "#f472b6",
    "kurd": "#22d3ee",
    "nahawand": "#34d399",
    "ajam": "#fbbf24",
    "sikah": "#c084fc",
    "nawa_athar": "#f97316",
    "nikriz": "#38bdf8",
    "": "#4a4672",
}

CONFIDENCE_TEXT = {"sure": "Sure", "likely": "Likely", "unsure": "Not sure", "": ""}
CONFIDENCE_COLOR = {"sure": GREEN, "likely": CYAN, "unsure": AMBER, "": MUTED}

FLATS = {"C#": "Db", "D#": "Eb", "G#": "Ab", "A#": "Bb"}

STYLE = f"""
QWidget {{ color: {TEXT}; font-family: 'Rubik', 'Segoe UI', 'Noto Sans Arabic', sans-serif; font-size: 14px; }}
QFrame#card {{ background: rgba(255,255,255,10); border: 1px solid rgba(255,255,255,20); border-radius: 22px; }}
QFrame#side {{ background: rgba(255,255,255,9); border-right: 1px solid rgba(255,255,255,18); }}
QLabel {{ background: transparent; border: none; }}
QLabel#h1 {{ font-size: 21px; font-weight: 700; }}
QLabel#h2 {{ font-size: 16px; font-weight: 700; }}
QLabel#muted {{ color: {MUTED}; font-size: 13px; }}
QLabel#caps {{ color: {MUTED}; font-size: 11px; font-weight: 700; letter-spacing: 1px; }}
QLabel#error {{ color: #fecdd3; background: rgba(251,113,133,40); border-radius: 12px; padding: 10px 14px; }}
QLineEdit {{ background: rgba(255,255,255,15); border: 1px solid rgba(255,255,255,28); border-radius: 14px;
  padding: 8px 14px; min-height: 24px; selection-background-color: {PURPLE}; }}
QLineEdit:focus {{ border: 1px solid {CYAN}; }}
QPushButton {{ background: rgba(255,255,255,15); border: 1px solid rgba(255,255,255,28); border-radius: 14px;
  padding: 8px 16px; min-height: 24px; font-weight: 500; }}
QPushButton:hover {{ background: rgba(255,255,255,30); }}
QPushButton:pressed {{ background: rgba(255,255,255,45); }}
QPushButton:focus {{ border: 1px solid {CYAN}; }}
QPushButton:disabled {{ color: #6b6793; background: rgba(255,255,255,8); }}
QPushButton#primary {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #06b6d4, stop:1 {PURPLE});
  border: 1px solid transparent; font-weight: 600; min-height: 28px; }}
QPushButton#primary:hover {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #22d3ee, stop:1 #c084fc); }}
QPushButton#primary:focus {{ border: 1px solid #ffffff; }}
QPushButton#primary:disabled {{ background: rgba(168,85,247,70); color: #b9b6dc; }}
QPushButton#link {{ background: transparent; border: 1px solid transparent; color: {MUTED}; }}
QPushButton#link:hover {{ color: {TEXT}; }}
QPushButton#link:focus {{ border: 1px solid {CYAN}; }}
QPushButton#link:disabled {{ color: #5a567e; }}
QPushButton#chip {{ border-radius: 12px; padding: 4px 12px; min-height: 22px; font-size: 12px; }}
QPushButton#chip:checked {{ background: rgba(34,211,238,55); border: 1px solid {CYAN}; }}
QPushButton::menu-indicator {{ width: 0; }}
QListWidget {{ background: transparent; border: none; outline: none; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 0; }}
QScrollBar::handle:vertical {{ background: rgba(255,255,255,45); border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
QMenu {{ background: {PANEL}; border: 1px solid #38345f; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 8px 22px; border-radius: 8px; }}
QMenu::item:selected {{ background: #2e2a58; }}
QToolTip {{ background: {PANEL}; color: {TEXT}; border: 1px solid #38345f; padding: 6px; }}
QDialog, QMessageBox {{ background: {PANEL}; }}
"""


def load_fonts(folder: str):
    if os.path.isdir(folder):
        for name in os.listdir(folder):
            if name.lower().endswith(".ttf"):
                QFontDatabase.addApplicationFont(os.path.join(folder, name))


def font(px: int, weight=QFont.Normal) -> QFont:
    f = QFont()
    f.setFamilies(["Rubik", "Segoe UI", "Noto Sans Arabic"])
    f.setPixelSize(max(1, int(px)))
    f.setWeight(weight)
    return f


def pretty(tonic: str) -> str:
    """A# half-sharp -> Bb half-sharp: the names musicians use."""
    head, _, rest = tonic.partition(" ")
    return FLATS.get(head, head) + (" " + rest if rest else "")


def fmt_time(s: float) -> str:
    s = max(0, int(s))
    return f"{s // 60}:{s % 60:02d}"


def _painter(widget) -> QPainter:
    p = QPainter(widget)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    return p


class Backdrop(QWidget):
    """Window background: deep indigo with a purple glow at the top."""

    def paintEvent(self, _):
        p = _painter(self)
        p.fillRect(self.rect(), QColor(BG))
        g = QRadialGradient(QPointF(self.width() * 0.75, 0), max(600, self.width() * 0.75))
        g.setColorAt(0, QColor("#2a1a5e"))
        g.setColorAt(1, QColor(12, 11, 31, 0))
        p.fillRect(self.rect(), g)


class Logo(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedHeight(48)

    def paintEvent(self, _):
        p = _painter(self)
        g = QLinearGradient(0, 0, 170, 0)
        g.setColorAt(0, QColor(CYAN))
        g.setColorAt(1, QColor(PINK))
        p.setPen(QPen(QBrush(g), 1))
        p.setFont(font(19, QFont.ExtraBold))
        p.drawText(QRectF(4, 0, self.width() - 4, 28), Qt.AlignLeft | Qt.AlignVCenter, "Maqam Detector")
        p.setPen(QColor(MUTED))
        p.setFont(font(13))
        p.drawText(QRectF(4, 26, 120, 22), Qt.AlignLeft | Qt.AlignVCenter, "كاشف المقام")


class Elided(QWidget):
    """One line of text that ends with "..." instead of pushing the window wider."""

    def __init__(self, px: int, weight=QFont.Normal, color=TEXT, align=Qt.AlignLeft):
        super().__init__()
        self.text, self.f, self.color, self.align = "", font(px, weight), color, align
        self.setFixedHeight(QFontMetrics(self.f).height() + 2)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    def setText(self, text: str):
        self.text = text
        self.setToolTip(text)
        self.update()

    def paintEvent(self, _):
        p = _painter(self)
        p.setFont(self.f)
        p.setPen(QColor(self.color))
        shown = QFontMetrics(self.f).elidedText(self.text, Qt.ElideRight, self.width())
        p.drawText(self.rect(), self.align | Qt.AlignVCenter, shown)


class Ring(QWidget):
    """The answer: maqam name inside a circle that is filled as far as the program is sure."""

    def __init__(self):
        super().__init__()
        self.big, self.small, self.value, self.color = "", "", 0.0, COLORS["nahawand"]
        self.setMinimumSize(150, 150)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_data(self, big: str, small: str, value: float, color: str):
        self.big, self.small, self.value, self.color = big, small, value, color
        self.setAccessibleName(f"{big} {small}, {int(value * 100)}%")
        self.update()

    def sizeHint(self):
        return QSize(250, 250)

    def paintEvent(self, _):
        p = _painter(self)
        d = min(self.width(), self.height()) - 4
        c = QPointF(self.width() / 2, self.height() / 2)
        ring = d * 0.064
        r = QRectF(c.x() - d / 2 + ring, c.y() - d / 2 + ring, d - 2 * ring, d - 2 * ring)
        col = QColor(self.color)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 20), ring))
        p.drawEllipse(r)
        span = -int(360 * 16 * max(0.0, min(1.0, self.value)))
        for width, alpha in ((ring * 2.2, 18), (ring * 1.6, 30), (ring, 255)):
            col.setAlpha(alpha)
            p.setPen(QPen(col, width, Qt.SolidLine, Qt.FlatCap))
            p.drawArc(r, 90 * 16, span)
        inner = r.adjusted(ring / 2, ring / 2, -ring / 2, -ring / 2)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(PANEL))
        p.drawEllipse(inner)
        size = d * 0.22
        while size > 12 and QFontMetrics(font(size, QFont.ExtraBold)).horizontalAdvance(self.big) > inner.width() * 0.84:
            size -= 2
        p.setPen(QColor(TEXT))
        p.setFont(font(size, QFont.ExtraBold))
        p.drawText(QRectF(inner.x(), c.y() - d * 0.24, inner.width(), d * 0.34), Qt.AlignCenter, self.big)
        p.setPen(QColor(self.color))
        p.setFont(font(max(12, d * 0.068), QFont.DemiBold))
        p.drawText(QRectF(inner.x(), c.y() + d * 0.12, inner.width(), d * 0.12), Qt.AlignCenter, self.small)


class Candidates(QWidget):
    """What it could be: one bar per maqam. Click a row to see and compare its notes."""

    picked = Signal(int)

    def __init__(self):
        super().__init__()
        self.items, self.selected, self.hover = [], 0, -1
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.set_row(48)

    def set_row(self, height: int):
        self.row = height
        self.setMinimumHeight(4 * height)
        self.update()

    def set_data(self, items):
        """items = [(english, arabic, tonic, probability, colour, tag)]"""
        self.items, self.selected = items, 0
        self.setAccessibleName("; ".join(f"{i[0]} on {i[2]} {int(i[3] * 100)}%" for i in items))
        self.update()

    def set_selected(self, i):
        self.selected = i
        self.update()

    def _row_at(self, y):
        i = int(y // self.row)
        return i if 0 <= i < len(self.items) else -1

    def mouseMoveEvent(self, e):
        self.hover = self._row_at(e.position().y())
        self.update()

    def leaveEvent(self, _):
        self.hover = -1
        self.update()

    def mousePressEvent(self, e):
        i = self._row_at(e.position().y())
        if i >= 0:
            self._pick(i)

    def keyPressEvent(self, e):
        step = {Qt.Key_Down: 1, Qt.Key_Up: -1}.get(e.key())
        if step and self.items:
            self._pick((self.selected + step) % len(self.items))
        else:
            super().keyPressEvent(e)

    def _pick(self, i):
        self.set_selected(i)
        self.picked.emit(i)

    def paintEvent(self, _):
        p = _painter(self)
        w = self.width()
        for i, (name, name_ar, tonic, prob, color, tag) in enumerate(self.items):
            y = i * self.row
            bar = y + self.row - (16 if self.row >= 48 else 13)
            top = y + (5 if self.row >= 48 else 3)
            if i in (self.selected, self.hover):
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(255, 255, 255, 20 if i == self.selected else 10))
                p.drawRoundedRect(QRectF(0, y + 1, w, self.row - 3), 10, 10)
            x = 10.0
            for text, f, col in ((name, font(15, QFont.DemiBold), TEXT), (name_ar, font(15), TEXT),
                                 ("on " + tonic, font(14), MUTED)):
                width = QFontMetrics(f).horizontalAdvance(text)
                p.setFont(f)
                p.setPen(QColor(col))
                p.drawText(QRectF(x, top, width + 2, 22), Qt.AlignLeft | Qt.AlignVCenter, text)
                x += width + 7
            if tag:
                f = font(11, QFont.DemiBold)
                width = QFontMetrics(f).horizontalAdvance(tag) + 18
                if x + width < w - 56:
                    bg = QColor(color)
                    bg.setAlpha(45)
                    p.setPen(Qt.NoPen)
                    p.setBrush(bg)
                    p.drawRoundedRect(QRectF(x + 3, top + 2, width, 19), 9, 9)
                    p.setFont(f)
                    p.setPen(QColor(color))
                    p.drawText(QRectF(x + 3, top + 2, width, 19), Qt.AlignCenter, tag)
            p.setFont(font(15, QFont.Bold))
            p.setPen(QColor(TEXT))
            p.drawText(QRectF(0, top, w - 10, 22), Qt.AlignRight | Qt.AlignVCenter, f"{int(prob * 100)}%")
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 20))
            p.drawRoundedRect(QRectF(10, bar, w - 20, 8), 4, 4)
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRectF(10, bar, max(9.0, (w - 20) * prob), 8), 4, 4)


class PlayButton(QAbstractButton):
    def __init__(self):
        super().__init__()
        self.playing = False
        self.setFixedSize(48, 48)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAccessibleName("Play")
        self.setToolTip("Play or pause (space)")

    def set_playing(self, playing):
        self.playing = playing
        self.setAccessibleName("Pause" if playing else "Play")
        self.update()

    def paintEvent(self, _):
        p = _painter(self)
        g = QLinearGradient(0, 0, 48, 48)
        g.setColorAt(0, QColor(CYAN))
        g.setColorAt(1, QColor(PURPLE))
        p.setPen(QPen(QColor("#ffffff"), 2) if self.hasFocus() or self.underMouse() else Qt.NoPen)
        p.setBrush(g)
        p.drawEllipse(QRectF(2, 2, 44, 44))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#ffffff"))
        if self.playing:
            p.drawRoundedRect(QRectF(17, 15, 5, 18), 1.5, 1.5)
            p.drawRoundedRect(QRectF(26, 15, 5, 18), 1.5, 1.5)
        else:
            p.drawPolygon(QPolygonF([QPointF(19, 14), QPointF(19, 34), QPointF(35, 24)]))


class Waveform(QWidget):
    """The song as bars, coloured by the maqam of each part. Click or drag to jump."""

    seek = Signal(float)

    def __init__(self):
        super().__init__()
        self.peaks, self.segments, self.duration, self.position = [], [], 1.0, 0.0
        self.setMinimumHeight(48)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName("Song position")

    def set_data(self, peaks, segments, duration):
        self.peaks, self.segments, self.duration, self.position = peaks, segments, max(duration, 0.1), 0.0
        self.update()

    def set_position(self, pos):
        self.position = pos
        self.update()

    def mousePressEvent(self, e):
        self.seek.emit(max(0.0, min(1.0, e.position().x() / self.width())) * self.duration)

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.LeftButton:
            self.mousePressEvent(e)

    def paintEvent(self, _):
        p = _painter(self)
        w, h = self.width(), self.height()
        n = max(20, int(w // 7))
        if not self.peaks:
            return
        step = w / n
        k = 0
        for i in range(n):
            a = int(i * len(self.peaks) / n)
            b = max(a + 1, int((i + 1) * len(self.peaks) / n))
            level = max(self.peaks[a:b])
            t = (i + 0.5) / n * self.duration
            while k < len(self.segments) - 1 and t >= self.segments[k]["end"]:
                k += 1
            col = QColor(COLORS.get(self.segments[k]["maqam"] if self.segments else "", COLORS[""]))
            if t > self.position:
                col.setAlpha(100)
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            bh = max(4.0, level * (h - 4))
            p.drawRoundedRect(QRectF(i * step + 1, (h - bh) / 2, max(2.0, step - 3), bh), 2, 2)


def _tone(freqs, lengths, path: str):
    """A soft plucked sound for each frequency, one after the other, saved as wav."""
    sr, parts = 44100, []
    for freq, dur in zip(freqs, lengths):
        t = np.arange(int(sr * dur)) / sr
        env = np.exp(-3.0 * t) * np.minimum(1, t * 200) * np.minimum(1, (dur - t) * 60)
        parts.append(env * sum(a * np.sin(2 * np.pi * freq * k * t) for k, a in ((1, 1.0), (2, 0.4), (3, 0.2), (4, 0.1))))
    data = (0.3 * np.concatenate(parts) / 1.7 * 32767).astype(np.int16)
    with wave.open(path, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(sr)
        f.writeframes(data.tobytes())


class Piano(QWidget):
    """Two octaves from C. Scale notes are lit, the home note has its own colour. Click a key to hear it."""

    scale_done = Signal()
    NAMES = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
    NOTE_S = 0.36

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(88)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setCursor(Qt.PointingHandCursor)
        self.lit, self.quarter, self.home, self.color = set(), set(), None, COLORS["nahawand"]
        self.keys, self.sounds, self.flash = [], {}, None
        self.sound_dir = tempfile.mkdtemp(prefix="maqam-piano-")
        self.queue, self.scale_sound = [], None
        self.timer = QTimer(self)
        self.timer.setInterval(int(self.NOTE_S * 1000))
        self.timer.timeout.connect(self._step)

    def sizeHint(self):
        return QSize(600, 150)

    def show_scale(self, maqam: str, tonic_cents: float):
        self.lit, self.quarter, self.home = set(), set(), None
        if maqam in MAQAMAT:
            base = int(round(tonic_cents / 50.0)) % 24  # quarter tones above C
            self.color = COLORS[maqam]
            self.home = (base + 1) // 2 % 12
            for deg, _ in MAQAMAT[maqam][2]:
                q = base + int(round(deg * 2))
                semi = (q + 1) // 2 % 12  # quarter tone: light the key above, mark it
                self.lit.add(semi)
                if q % 2:
                    self.quarter.add(semi)
            self.setAccessibleName(f"Notes of {MAQAMAT[maqam][0]}: " + ", ".join(self.NAMES[s] for s in sorted(self.lit)))
        self.update()

    @property
    def playing_scale(self):
        return self.timer.isActive()

    def play_scale(self, maqam: str, tonic_cents: float, name_cents: float):
        """Up and back down, at the pitch of the song (tonic_cents); name_cents places it on the keys."""
        self.stop_scale()
        degrees = [d for d, _ in MAQAMAT[maqam][2]] + [12]
        degrees += degrees[-2::-1]
        base = 261.63 * 2 ** (tonic_cents / 1200) / (2 if tonic_cents > 700 else 1)
        lengths = [self.NOTE_S] * (len(degrees) - 1) + [1.1]
        path = os.path.join(self.sound_dir, f"scale_{maqam}_{int(tonic_cents)}.wav")
        _tone([base * 2 ** (d / 12) for d in degrees], lengths, path)
        self.scale_sound = QSoundEffect(self)
        self.scale_sound.setSource(QUrl.fromLocalFile(path))
        self.scale_sound.play()
        start = int(round(name_cents / 50.0)) % 24
        self.queue = [(start + int(round(d * 2)) + 1) // 2 for d in degrees]
        self._step()
        self.timer.start()

    def stop_scale(self):
        was = self.timer.isActive()
        self.timer.stop()
        self.queue, self.flash = [], None
        if self.scale_sound:
            self.scale_sound.stop()
        self.update()
        if was:
            self.scale_done.emit()

    def _step(self):
        if not self.queue:
            self.timer.stop()
            self.flash = None
            self.update()
            self.scale_done.emit()
            return
        self.flash = self.queue.pop(0)
        self.update()

    def _fill(self, semi: int, black: bool) -> QColor:
        pc = semi % 12
        if semi == self.flash:
            return QColor("#ffffff")
        if pc == self.home:
            return QColor(AMBER if self.color in (COLORS["bayati"], COLORS["hijazkar"], COLORS["sikah"]) else PINK)
        if pc in self.lit:
            return QColor(self.color).darker(145) if black else QColor(self.color)
        return QColor("#08071a" if black else KEY)

    def paintEvent(self, _):
        p = _painter(self)
        whites = [0, 2, 4, 5, 7, 9, 11]
        w, h = self.width() / 14, self.height()
        layout = []
        for i in range(14):
            semi = whites[i % 7] + 12 * (i // 7)
            layout.append((QRectF(i * w + 2, 0, w - 4, h), semi, False))
        for i in range(14):
            if whites[i % 7] not in (4, 11):
                semi = whites[i % 7] + 12 * (i // 7) + 1
                layout.append((QRectF((i + 1) * w - w * 0.3, 0, w * 0.6, h * 0.6), semi, True))
        for r, semi, black in layout:
            pc = semi % 12
            fill = self._fill(semi, black)
            p.setPen(QPen(QColor(BG), 2) if black else Qt.NoPen)
            p.setBrush(fill)
            p.drawRoundedRect(r, 8 if not black else 6, 8 if not black else 6)
            light = fill.lightness() > 120
            p.setPen(QColor("#10122a" if light else ("#ffffff" if pc in self.lit else MUTED)))
            p.setFont(font(11 if black else 13, QFont.DemiBold))
            name = self.NAMES[pc] + (" ●" if pc == self.home else "")
            p.drawText(r.adjusted(0, 0, 0, -8), Qt.AlignBottom | Qt.AlignHCenter, name)
            if pc in self.quarter:
                p.setFont(font(10, QFont.Bold))
                p.drawText(r.adjusted(0, 0, 0, -26), Qt.AlignBottom | Qt.AlignHCenter, "½♭")
        self.keys = layout[::-1]  # black keys sit on top, so they are tested first

    def mousePressEvent(self, e):
        for r, semi, _ in self.keys:
            if r.contains(e.position()):
                self._play(semi, -50 if semi % 12 in self.quarter else 0)
                return

    def _play(self, semi, cents):
        key = (semi, cents)
        if key not in self.sounds:
            path = os.path.join(self.sound_dir, f"n{semi}_{cents + 100}.wav")
            _tone([261.63 * 2 ** ((semi * 100 + cents) / 1200)], [1.2], path)
            s = QSoundEffect(self)
            s.setSource(QUrl.fromLocalFile(path))
            self.sounds[key] = s
        self.sounds[key].play()


class SongDelegate(QStyledItemDelegate):
    """Sidebar row: song title, and its maqam in the maqam's colour."""

    def sizeHint(self, option, index):
        return QSize(150, 58)

    def paint(self, p, option, index):
        title, maqam, label = index.data(Qt.UserRole + 1)
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(option.rect).adjusted(0, 2, 0, -4)
        chosen = option.state & QStyle.State_Selected
        if chosen or option.state & QStyle.State_MouseOver:
            path = QPainterPath()
            path.addRoundedRect(r, 14, 14)
            p.fillPath(path, QColor(255, 255, 255, 26 if chosen else 12))
        f = font(14)
        p.setFont(f)
        p.setPen(QColor(TEXT))
        text = QFontMetrics(f).elidedText(title, Qt.ElideRight, int(r.width() - 22))
        p.drawText(QRectF(r.x() + 11, r.y() + 6, r.width() - 22, 20), Qt.AlignLeft | Qt.AlignVCenter, text)
        p.setFont(font(12))
        p.setPen(QColor(COLORS.get(maqam, MUTED)))
        p.drawText(QRectF(r.x() + 11, r.y() + 28, r.width() - 22, 18), Qt.AlignLeft | Qt.AlignVCenter, "● " + label)
        p.restore()


class DropZone(QFrame):
    """Dashed box of the start screen. The whole window accepts drops; this one shows where."""

    def __init__(self):
        super().__init__()
        self.active = False

    def set_active(self, active):
        self.active = active
        self.update()

    def paintEvent(self, _):
        p = _painter(self)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        p.setBrush(QColor(34, 211, 238, 30) if self.active else QColor(255, 255, 255, 8))
        pen = QPen(QColor(CYAN if self.active else "#5b4fa8"), 2, Qt.DashLine)
        p.setPen(pen)
        p.drawRoundedRect(r, 26, 26)


class Steps(QWidget):
    """Progress while analyzing: a filling circle and the steps with a tick on the finished ones."""

    def __init__(self):
        super().__init__()
        self.steps, self.current, self.value = [], 0, 0.0
        self.setFixedSize(360, 400)

    def start(self, from_link: bool):
        self.steps = (["Downloading from YouTube"] if from_link else []) + [
            "Reading the audio", "Finding the notes", "Listening to the instruments", "Finding the maqam"]
        self.current, self.value = 0, 0.0
        self.update()

    def set_progress(self, stage: str, value: float):
        if stage in self.steps:
            self.current = self.steps.index(stage)
        elif stage == "Done":
            self.current = len(self.steps)
        self.value = value
        self.setAccessibleName(f"{stage}, {int(value * 100)}%")
        self.update()

    def paintEvent(self, _):
        p = _painter(self)
        r = QRectF((self.width() - 150) / 2, 10, 150, 150)
        p.setPen(QPen(QColor(255, 255, 255, 22), 12))
        p.drawEllipse(r)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, QColor(CYAN))
        g.setColorAt(1, QColor(PINK))
        p.setPen(QPen(QBrush(g), 12, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(r, 90 * 16, -int(360 * 16 * self.value))
        p.setPen(QColor(TEXT))
        p.setFont(font(30, QFont.ExtraBold))
        p.drawText(r, Qt.AlignCenter, f"{int(self.value * 100)}%")
        for i, name in enumerate(self.steps):
            y = 196 + i * 36
            done, now = i < self.current, i == self.current
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(GREEN if done else CYAN if now else "#3a3666"))
            p.drawEllipse(QRectF(48, y + 4, 18, 18))
            if done:
                p.setPen(QPen(QColor(BG), 2.4, Qt.SolidLine, Qt.RoundCap))
                p.drawPolyline(QPolygonF([QPointF(52, y + 13), QPointF(55.5, y + 16.5), QPointF(62, y + 10)]))
            p.setPen(QColor(TEXT if now else MUTED))
            p.setFont(font(15, QFont.DemiBold if now else QFont.Normal))
            p.drawText(QRectF(80, y, 270, 26), Qt.AlignLeft | Qt.AlignVCenter, name)
