"""Maqam scales, in semitones above the tonic (1.5 = three quarter tones).

Each degree has a weight: the tonic and the ghammaz (the note where the
second jins starts) are heard most, so they count more when we compare.
"""

# key: (English name, Arabic name, [(degree, weight), ...])
MAQAMAT = {
    "rast": ("Rast", "راست", [(0, 1.0), (2, 0.6), (3.5, 0.8), (5, 0.6), (7, 0.9), (9, 0.5), (10.5, 0.5)]),
    "bayati": ("Bayati", "بياتي", [(0, 1.0), (1.5, 0.8), (3, 0.7), (5, 0.9), (7, 0.6), (8, 0.5), (10, 0.5)]),
    "saba": ("Saba", "صبا", [(0, 1.0), (1.5, 0.8), (3, 0.9), (4, 0.8), (7, 0.5), (8, 0.5), (10, 0.4)]),
    "hijaz": ("Hijaz", "حجاز", [(0, 1.0), (1, 0.8), (4, 0.8), (5, 0.7), (7, 0.7), (8, 0.5), (10, 0.5)]),
    "hijazkar": ("Hijazkar", "حجاز كار", [(0, 1.0), (1, 0.7), (4, 0.7), (5, 0.6), (7, 0.9), (8, 0.6), (11, 0.6)]),
    "kurd": ("Kurd", "كرد", [(0, 1.0), (1, 0.8), (3, 0.7), (5, 0.8), (7, 0.6), (8, 0.5), (10, 0.5)]),
    "nahawand": ("Nahawand", "نهاوند", [(0, 1.0), (2, 0.7), (3, 0.8), (5, 0.7), (7, 0.9), (8, 0.6), (10, 0.4), (11, 0.4)]),
    "ajam": ("Ajam", "عجم", [(0, 1.0), (2, 0.6), (4, 0.8), (5, 0.6), (7, 0.9), (9, 0.5), (11, 0.6)]),
    "sikah": ("Sikah", "سيكاه", [(0, 1.0), (1.5, 0.7), (3.5, 0.8), (5.5, 0.6), (7, 0.6), (8.5, 0.5), (10.5, 0.5)]),
    "nawa_athar": ("Nawa Athar", "نوا أثر", [(0, 1.0), (2, 0.6), (3, 0.7), (6, 0.8), (7, 0.9), (8, 0.7), (11, 0.7)]),
    "nikriz": ("Nikriz", "نكريز", [(0, 1.0), (2, 0.7), (3, 0.7), (6, 0.8), (7, 0.9), (9, 0.5), (10, 0.5)]),
}

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def tonic_name(pitch_class_cents: float) -> str:
    """Pitch class in cents above C (0-1200) -> name, with half-flats for quarter tones."""
    quarter = int(round(pitch_class_cents / 50.0)) % 24
    if quarter % 2 == 0:
        return NOTE_NAMES[quarter // 2]
    # a quarter tone: E half-flat, B half-flat ... or C half-sharp when the note above is a sharp
    above = NOTE_NAMES[((quarter + 1) // 2) % 12]
    if "#" not in above:
        return f"{above} half-flat"
    return f"{NOTE_NAMES[quarter // 2]} half-sharp"
