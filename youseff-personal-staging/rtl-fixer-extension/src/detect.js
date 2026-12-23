// Direction rule shared by the content script and the Node tests.
// Loaded as a classic script in the page (sets globalThis.RtlFixerDetect)
// and with require() in Node.
(function (root) {
  "use strict";

  // Letters of right-to-left scripts. Arabic covers Persian and Urdu too.
  const RTL_LETTER_RE =
    /[\p{Script=Arabic}\p{Script=Hebrew}\p{Script=Syriac}\p{Script=Thaana}\p{Script=Nko}]/u;
  const ANY_LETTER_RE = /\p{L}/u;
  const FIRST_LETTER_RE = /\p{L}/u;

  // Quick pre-check used before any DOM work: does the text hold an RTL letter at all?
  const HAS_RTL_RE =
    /[֐-ࣿיִ-﷿ﹰ-﻿]/;

  // Links and emails are always Latin, whatever language the sentence is in, so
  // they must not vote. The lookbehind pins matches to a token start: an
  // unanchored version goes quadratic on long minified strings (documented
  // freeze in ekrako/bidi on a 270 KB inline script).
  const NEUTRAL_TOKEN_RE =
    /(?<=^|\s)[\p{P}\p{S}]*(?:(?:[a-z][a-z0-9+.-]*:\/\/|www\.|mailto:)\S+|\S+@[\w-]+(?:\.[\w-]+)+)/giu;

  // Text longer than this is judged on its start only: enough words to decide,
  // and it keeps the cost of a huge block flat.
  const MAX_CHARS = 2000;

  // Share of RTL words at or above which the block is RTL.
  const RTL_SHARE = 0.5;
  // Between this share and RTL_SHARE the first word decides.
  const MIXED_SHARE = 0.3;

  function hasRtl(text) {
    return HAS_RTL_RE.test(text);
  }

  function hasLetter(text) {
    return ANY_LETTER_RE.test(text);
  }

  // Direction of one word, from the script of its first letter.
  // "الrtl" is Arabic (prefix glued to a Latin word), "npm" is LTR, "500" is neutral.
  function wordDirection(word) {
    const m = FIRST_LETTER_RE.exec(word);
    if (!m) return null;
    return RTL_LETTER_RE.test(m[0]) ? "rtl" : "ltr";
  }

  // Counts words per direction. mode "force" lowers the bar: any RTL word makes
  // the block RTL (the per-site "Always RTL" setting).
  function analyze(text, mode) {
    const sample = text.length > MAX_CHARS ? text.slice(0, MAX_CHARS) : text;
    const prose = sample.replace(NEUTRAL_TOKEN_RE, " ");
    let rtl = 0;
    let ltr = 0;
    let first = null;
    const words = prose.split(/\s+/);
    for (let i = 0; i < words.length; i++) {
      const d = wordDirection(words[i]);
      if (!d) continue;
      if (!first) first = d;
      if (d === "rtl") rtl++;
      else ltr++;
    }
    return { dir: decide(rtl, ltr, first, mode), rtl, ltr, first };
  }

  function decide(rtl, ltr, first, mode) {
    if (rtl === 0 && ltr === 0) return null;
    if (rtl === 0) return "ltr";
    if (mode === "force") return "rtl";
    const share = rtl / (rtl + ltr);
    if (share >= RTL_SHARE) return "rtl";
    if (share >= MIXED_SHARE) return first;
    return "ltr";
  }

  function directionOf(text, mode) {
    return analyze(text, mode).dir;
  }

  const api = {
    hasRtl,
    hasLetter,
    wordDirection,
    analyze,
    directionOf,
    MAX_CHARS,
    RTL_SHARE,
    MIXED_SHARE,
  };

  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.RtlFixerDetect = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
