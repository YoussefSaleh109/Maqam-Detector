# RTL Fixer

Mixed Arabic and English text, in the right order, on any website.

When Arabic and English are written together, browsers often show the words in the wrong order,
put the punctuation on the wrong side and align the text to the wrong edge. RTL Fixer finds those
blocks and gives each one the direction of the language it is written in. It works by itself on
every site.

![Before and after: mixed Arabic and English lines, list and table](docs/before-after.png)

## Features

- **Automatic** on every website, including content that loads later: chats, feeds and AI answers that stream in.
- **Smart direction**: each block follows the language most of its words are written in. Links and emails do not count.
- **Only fixes what is broken**: a single Arabic word on an English page, or an English name on an Arabic page, is left alone.
- **Typing**: text boxes switch direction as you type.
- **Lists stay tidy**: a list follows the direction most of its items have, so all bullets stay on one side.
- **Safe**: never rewrites text, skips code blocks, and respects pages that set their own direction.
- **Fully reversible**: switch it off and every page goes back exactly to how it was.
- **Per-site control**: Auto, Always RTL, or Off for each site.
- **Shortcut**: Alt+Shift+R turns the current site on or off.
- **Private**: no network requests, no tracking, no analytics. The only permission is storing your settings.

## Install

Works in Chrome, Edge, Brave and other Chromium browsers.

1. Click **Code** → **Download ZIP** on this page and unzip it (or clone the repo).
2. Open `chrome://extensions` (Edge: `edge://extensions`, Brave: `brave://extensions`).
3. Turn on **Developer mode** (top right).
4. Click **Load unpacked** and choose the unzipped folder (the one with `manifest.json`).
5. Pin RTL Fixer from the puzzle icon to reach its popup.

To update: download the new version, replace the folder, and press the reload arrow on the extension card.

## Use

- Nothing to set up: open any page with mixed Arabic and English.
- **Popup**: one switch for all sites, and a mode for the current site:
  - **Auto**: each block gets the direction of the language most of it is written in.
  - **Always RTL**: any block with an Arabic word is shown right-to-left.
  - **Off**: the site is shown as its authors made it.
- The popup also shows how many blocks were fixed on the page.

<img src="docs/popup.png" alt="RTL Fixer popup" width="320">
- **Alt+Shift+R** turns the current site on or off. Change it at `chrome://extensions/shortcuts`.

## How it decides

- Words are counted by the script of their first letter, so `الrtl` counts as Arabic and `500` counts as neither.
- 50% or more Arabic words: right-to-left. 30–50%: the first word decides. Under 30%: left-to-right.
- On an Arabic page, English is turned left-to-right only when it is a sentence (3 words or more).
- On an English page, Arabic is turned right-to-left when it is mixed with English, has 2 or more words, or carries punctuation or numbers.

## Known limits

- Google Docs, Sheets, Figma and other apps that draw text on a canvas cannot be changed by any extension.
- Browser pages (`chrome://`, the Web Store) do not allow extensions.
- A block that holds lines in both languages gets one direction for the whole block.
- In rich editors (chat boxes, comment fields) each paragraph follows its first letter, so a line that starts with an English word stays left-to-right while you type.
- A short Arabic label in front of a long English quote shows left-to-right, because most of its words are English.

## How it works

- `src/detect.js`: the direction rule (pure functions, shared with the tests).
- `src/content.js`: finds text blocks and sets only a `dir` attribute plus `data-rtlfix*` markers. It keeps a site's own `dir` value to restore it exactly, follows page changes with a MutationObserver in small idle-time batches, and has a circuit breaker that pauses on pages that keep undoing the fix.
- `src/content.css`: alignment and editor rules, active only while the fixer is on.
- `src/background.js`: the keyboard shortcut.
- `popup/`: the popup.

## Development

No build step and no dependencies.

- `npm test`: unit tests for the direction rule (Node 20+).
- `npm run test:browser`: loads the extension in headless Chrome and checks the pages in `test/pages/`. It needs `puppeteer-core` and Chrome; set `PUPPETEER_CORE` and `CHROME` if they are not in the default places.
- `npm run icons`: redraws the icons (Python + Pillow).

## Credits

Built after studying ekrako/bidi, BNhashem16/bidi-fixer, OAbouHajar/AutoRTL and EzzEl-Din/arabic-rtl-fixer.
The link and email pattern in `src/detect.js` comes from ekrako/bidi, MIT License, Copyright (c) 2026 Eran Krakovsky
(see `THIRD_PARTY_LICENSE-ekrako-bidi.txt`).

## License

MIT
