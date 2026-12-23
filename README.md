# Maqam Detector

Desktop program that finds the maqam of a song: drop an audio file on it, open one, or paste a YouTube link.
It shows the maqam with its tonic in a ring (as full as the program is sure), the other possible maqamat with a
percentage, the song as a clickable waveform, and the notes of the scale on a piano.

Maqamat it knows: Rast, Bayati, Saba, Hijaz, Hijazkar, Kurd, Nahawand, Ajam, Sikah, Nawa Athar, Nikriz.

**[Download for Windows](../../releases/latest/download/Maqam-Detector.exe)** (one file, 170 MB, free)

## Install (Windows 10 or 11, 64-bit)

There is nothing to install: Python, the AI models, ffmpeg and the YouTube downloader are inside the file.

1. Click **Download for Windows** above.
2. Move `Maqam-Detector.exe` wherever you like, for example the Desktop.
3. Double-click it.
4. Windows may show "Windows protected your PC", because the file is not signed with a paid certificate.
   Click **More info**, then **Run anyway**.
5. The first start takes 10-20 seconds while Windows unpacks it. Later starts are faster.

## Use it

Drop a song on the window, click "Open audio file..." (mp3, wav, m4a, flac, ogg, mp4...) or paste a YouTube link.
Audio files work without internet; YouTube links need it.

- Click a name under "What it could be" to see its notes on the piano; "Hear this scale" plays it.
- The waveform takes the colour of the maqam of each part; click it to jump, space plays and pauses.
- Your songs stay in the list on the left and open again at once. Right-click one to remove it.
- "Is it right?": answer Yes, or pick the right maqam. It is saved on your computer in
  `%APPDATA%\Maqam Detector\corrections.csv` (nothing is sent anywhere); those rows can be used to train a better model.

## If something goes wrong

| Problem | What to do |
|---|---|
| The browser blocks the download | Open the downloads list and choose **Keep**. |
| Your antivirus removes the file | Single-file Python programs are sometimes flagged by mistake. Restore it and allow it, or run from the source code below. |
| Nothing appears after double-click | Wait 20 seconds. If it still does not open, restart the computer and try again. |
| A YouTube link fails | YouTube changes often. Save the song as a file and open the file, or get the newest version of the program. |

## Update or remove

To update, download the new file and replace the old one; your songs stay.
To remove, delete the exe. To also delete your saved songs and answers, delete the folder `%APPDATA%\Maqam Detector`.

<div dir="rtl">

## طريقة التشغيل

1. اضغط **Download for Windows** فوق، ونزّل الملف (170 ميجا). مفيش تثبيت.
2. افتح الملف بضغطتين.
3. لو ظهرت رسالة "Windows protected your PC" اضغط **More info** ثم **Run anyway**.
4. أول فتحة بتاخد من 10 لـ 20 ثانية.
5. اسحب الأغنية على الشباك، أو اضغط **Open audio file**، أو الصق لينك يوتيوب.

البرنامج مساعد للأذن مش بديل عنها: أول اسم بيطلع صح في حوالي 6 من كل 10 أغاني.

</div>

## Run from the source code (developers)

Windows: install Python 3.10+, double-click `install.bat`, then `run.bat`.
Mac / Linux: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`, then `./run.sh`.
Command line: `python cli.py <file or YouTube link> [--json result.json]`.

Build the exe on Windows: `build-exe.bat`. Build it on Linux with wine: `packaging/build-windows-on-linux.sh`.

## How it works

1. ffmpeg decodes the audio (YouTube via yt-dlp, on your own computer).
2. CREPE "tiny" (a neural pitch tracker, run with onnxruntime) follows the sung or leading line, every 10 ms.
3. It also listens to the whole band: the held bass notes (drums removed) and which notes the instruments play.
   The singer alone often hides the home note; the bass and the chords usually show it.
4. Every maqam is tried on every possible home note. What counts: which notes are used and held, where phrases
   end, the fifth or fourth degree (ghammaz), and the last notes of the song.
5. A small model trained on labelled songs turns that into one percentage per maqam, for the song as a whole.
6. The timeline shows a second maqam only when about a minute of singing uses notes outside the home scale.
   Moving to a maqam that shares the same notes is not shown as a change.

Some maqamat use the very same notes (Nahawand on Bb, Kurd on F, Ajam on Db). Only the home note tells them
apart. When the program cannot settle it, it names both.

## How accurate it is (measured, not promised)

217 labelled songs and pieces, each scored by a model that never heard that artist:

| | all 217 | 39 full songs |
|---|---|---|
| first name is right | 58% | 62% |
| one of the first two names is right | 79% | 82% |

The percentage on screen means something:

- 50% or more (more than half of the songs): first name right 69%, one of the first two 86%.
- "Sure", 90% or more (rare, 11 songs): first name right 91%.
- "Not sure", under 50%: treat the first two or three names as candidates.

Right first answers per maqam: Saba 8/8, Nawa Athar 4/6, Kurd 14/22, Ajam 8/13, Rast 25/43, Bayati 13/23,
Hijaz 17/30, Nahawand 11/20, Nikriz 3/6, Sikah 15/31, Hijazkar 7/15.

Limits of these numbers: most entries are short clips from MaqamWorld, only 39 are full songs; some labels
rest only on Arabic Wikipedia; a few choices (which model, the timeline rule) were made on these same songs,
so expect a couple of points less on new music. It is a helper for a musician's ear, not a replacement.

## Train again (more songs = better)

`training/songs.csv` has one row per song: maqam, artist and the link to the audio. Add your own rows with the
maqam you are sure of, put their audio files in a folder named by the `id` column, then:

```
pip install torch scikit-learn
python training/train_songs.py cache/ --audio songs-folder/
```

It prints the accuracy on artists the model did not learn from, then writes `maqam_detector/model.json`.
Songs without a cached or local audio file are left out, so download the listed audio first to keep all of them.

## Third-party software

The exe includes: Python (PSF), Qt for Python / PySide6 (LGPL), FFmpeg (GPL, source at <https://ffmpeg.org>),
yt-dlp (Unlicense), Deno (MIT), ONNX Runtime (MIT), NumPy (BSD), the CREPE pitch model (MIT) and the Rubik font
(SIL Open Font License, `maqam_detector/fonts/OFL.txt`).
