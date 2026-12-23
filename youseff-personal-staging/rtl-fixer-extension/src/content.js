// RTL Fixer content script.
// Finds text blocks with Arabic (or other right-to-left) words, decides their
// direction with RtlFixerDetect and sets only a `dir` attribute plus markers.
// Text is never rewritten, and every change is undone exactly when switched off.
(function () {
  "use strict";
  if (window.__rtlFixerLoaded) return;
  window.__rtlFixerLoaded = true;

  const D = globalThis.RtlFixerDetect;

  const MARK = "data-rtlfix"; // direction we set: "rtl" | "ltr"
  const ORIG = "data-rtlfix-orig"; // the site's own dir value, present only if it had one
  const ALIGN = "data-rtlfix-align"; // alignment we flipped: "right" | "left"
  const MARK_SEL = "[" + MARK + "]";
  const ROOT_ON = "rtlfix-on"; // class on <html> while the fixer is active
  const ROOT_PAUSED = "rtlfix-paused"; // class on <html> after the circuit breaker stopped it

  // Never looked into: code, media, form controls (fields are handled apart).
  const SKIP_TAGS = new Set([
    "SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "IFRAME", "OBJECT", "EMBED",
    "CANVAS", "AUDIO", "VIDEO", "SVG", "MATH", "CODE", "PRE", "KBD", "SAMP",
    "VAR", "TEXTAREA", "INPUT", "SELECT", "OPTION", "BUTTON",
  ]);
  // Inline by nature: no style lookup needed when collecting a block's text.
  const INLINE_TAGS = new Set([
    "A", "ABBR", "B", "BDI", "BDO", "BR", "CITE", "DATA", "DEL", "DFN", "EM", "FONT",
    "I", "IMG", "INS", "LABEL", "MARK", "Q", "S", "SMALL", "SPAN", "STRONG", "SUB",
    "SUP", "TIME", "U", "WBR",
  ]);
  const LIST_TAGS = new Set(["UL", "OL", "MENU"]);

  // Circuit breaker: a page that keeps undoing our fix and re-rendering would
  // make us rewrite the same elements forever. Count those rewrites.
  const BREAKER_WINDOW_MS = 2000;
  const BREAKER_MAX_REWRITES = 150;
  const BREAKER_PAUSE_MS = 5000;
  const BREAKER_MAX_TRIPS = 3;

  // On a right-to-left page a lone English word or name already reads fine;
  // only English with this many words (a sentence) is turned left-to-right.
  const MIN_LTR_WORDS = 3;
  // Punctuation and digits: around a single Arabic word they land on the wrong side.
  const NEUTRAL_RE = /[\p{P}\p{N}]/u;

  const SLICE_MS = 12; // work per slice before yielding to the page
  const MUTATION_DELAY_MS = 100; // gathers bursts (typing, streaming) into one pass

  const host = topHost();
  let settings = { enabled: true, sites: {} };
  let mode = "off"; // "auto" | "force" | "off"
  let pageStopped = false; // breaker tripped too often: off until reload

  const naturalDir = new WeakMap(); // element -> direction the page gave it before us
  const naturalAlign = new WeakMap(); // element -> text-align before us
  const shadowRoots = new Set();
  let styleCache = new Map();

  const pendingScan = new Set(); // nodes added since the last pass
  const pendingRecheck = new Set(); // nodes whose unit must be re-judged even without RTL text
  let scheduled = false;
  let mutationTimer = 0;

  // Work of the running pass, done in slices.
  const scanTasks = []; // { walker, nested: element whose inner blocks are re-judged }
  let unitQueue = [];
  let unitHead = 0;
  const unitPending = new Set();
  const listsSeen = new Set();
  let running = false;

  let rewrites = [];
  let pausedUntil = 0;
  let trips = 0;

  // ---------- settings ----------

  function topHost() {
    const ancestors = location.ancestorOrigins;
    if (ancestors && ancestors.length) {
      try {
        return new URL(ancestors[ancestors.length - 1]).hostname;
      } catch (_) {
        /* fall through */
      }
    }
    return location.hostname;
  }

  function modeFrom(s) {
    if (!s.enabled) return "off";
    const site = s.sites && s.sites[host];
    return site === "off" || site === "force" ? site : "auto";
  }

  function applySettings(next) {
    settings = next;
    const nextMode = pageStopped ? "off" : modeFrom(settings);
    if (nextMode === mode) return;
    const wasOn = mode !== "off";
    mode = nextMode;
    if (mode === "off") {
      stop();
    } else if (!wasOn) {
      start();
    } else {
      // auto <-> force: re-judge everything already handled plus a fresh scan
      for (const el of allMarked()) pendingRecheck.add(el);
      pendingScan.add(document.documentElement);
      schedule(true);
    }
  }

  chrome.storage.sync.get({ enabled: true, sites: {} }, (s) => applySettings(s));
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area !== "sync") return;
    const next = { ...settings };
    if (changes.enabled) next.enabled = changes.enabled.newValue !== false;
    if (changes.sites) next.sites = changes.sites.newValue || {};
    applySettings(next);
  });

  chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
    if (!msg || msg.type !== "rtlfix:status" || window !== window.top) return;
    sendResponse({
      host,
      mode,
      enabled: settings.enabled,
      siteMode: (settings.sites && settings.sites[host]) || "auto",
      fixed: allMarked().length,
      stopped: pageStopped,
      paused: Date.now() < pausedUntil,
    });
  });

  // ---------- start / stop ----------

  const observer = new MutationObserver(onMutations);
  const OBSERVE = { childList: true, subtree: true, characterData: true };

  function start() {
    document.documentElement.classList.add(ROOT_ON);
    observer.observe(document.documentElement, OBSERVE);
    for (const root of shadowRoots) observer.observe(root, OBSERVE);
    document.addEventListener("input", onFieldEvent, true);
    document.addEventListener("focusin", onFieldEvent, true);
    pendingScan.add(document.documentElement);
    schedule(true);
  }

  function stop() {
    observer.disconnect();
    clearTimeout(mutationTimer);
    mutationTimer = 0;
    dropWork();
    document.removeEventListener("input", onFieldEvent, true);
    document.removeEventListener("focusin", onFieldEvent, true);
    for (const el of allMarked()) restore(el);
    document.documentElement.classList.remove(ROOT_ON);
  }

  function dropWork() {
    pendingScan.clear();
    pendingRecheck.clear();
    scanTasks.length = 0;
    unitQueue = [];
    unitHead = 0;
    unitPending.clear();
    listsSeen.clear();
  }

  function allMarked() {
    const found = Array.from(document.querySelectorAll(MARK_SEL));
    for (const root of shadowRoots) {
      if (root.host && root.host.isConnected) found.push(...root.querySelectorAll(MARK_SEL));
      else shadowRoots.delete(root);
    }
    return found;
  }

  // ---------- scheduling ----------

  function onMutations(records) {
    if (Date.now() < pausedUntil) return;
    for (const r of records) {
      if (r.type === "characterData") {
        pendingRecheck.add(r.target);
      } else {
        for (const n of r.addedNodes) pendingScan.add(n);
        if (r.removedNodes.length) pendingRecheck.add(r.target);
      }
    }
    if (!mutationTimer) {
      mutationTimer = setTimeout(() => {
        mutationTimer = 0;
        schedule(false);
      }, MUTATION_DELAY_MS);
    }
  }

  function schedule(now) {
    if (scheduled) return;
    scheduled = true;
    const run = () => {
      scheduled = false;
      intake();
    };
    if (now || typeof requestIdleCallback !== "function") setTimeout(run, 0);
    else requestIdleCallback(run, { timeout: 200 });
  }

  // Turns pending nodes into scan tasks and units, then starts the slices.
  function intake() {
    if (mode === "off") return;
    styleCache = new Map();
    for (const node of takeAll(pendingRecheck)) {
      // Only text we care about, or a place we already fixed (text removed or
      // turned English): a ticking clock on an English page costs nothing.
      if (node.nodeType === Node.TEXT_NODE) {
        const parent = node.parentElement;
        if (parent && (wanted(node.data) || parent.closest(MARK_SEL))) addUnit(unitOf(parent));
      } else if (node.nodeType === Node.ELEMENT_NODE) {
        if (node.closest(MARK_SEL)) addUnit(unitOf(node));
      }
    }
    for (const node of takeAll(pendingScan)) {
      if (!node.isConnected) continue;
      if (node.nodeType === Node.TEXT_NODE) {
        if (wanted(node.data)) addUnit(unitOf(node.parentElement));
      } else if (node.nodeType === Node.ELEMENT_NODE && SKIP_TAGS.has(node.tagName)) {
        if (isField(node) && node.value) judgeField(node);
      } else if (node.nodeType === Node.ELEMENT_NODE || node.nodeType === Node.DOCUMENT_FRAGMENT_NODE) {
        if (node.nodeType === Node.ELEMENT_NODE && node.shadowRoot) adoptShadowRoot(node.shadowRoot);
        scanTasks.push({ walker: makeWalker(node), nested: null });
      }
    }
    if (!running) {
      running = true;
      slice();
    }
  }

  // One slice: scan for text, decide directions (style reads only), then write
  // all changes together. Reading and writing in turns would make the browser
  // recompute styles for every block.
  function slice() {
    if (mode === "off" || Date.now() < pausedUntil) {
      running = false;
      return;
    }
    const start = performance.now();
    const budgetScan = start + SLICE_MS / 2;
    const budgetAll = start + SLICE_MS;
    styleCache = new Map();

    while (scanTasks.length && performance.now() < budgetScan) {
      const task = scanTasks[0];
      let n;
      let k = 0;
      while ((n = task.walker.nextNode())) {
        if (task.nested) {
          // Inner blocks of a block whose direction we just changed: they
          // inherited it, so each one with letters is judged on its own text.
          if (D.hasLetter(n.data)) {
            const u = unitOf(n.parentElement);
            if (u && u !== task.nested && u.tagName !== "LI") addUnit(u);
          }
        } else if (wanted(n.data)) {
          addUnit(unitOf(n.parentElement));
        }
        if (++k % 64 === 0 && performance.now() >= budgetScan) break;
      }
      if (!n) scanTasks.shift();
    }

    const writes = [];
    while (unitHead < unitQueue.length && performance.now() < budgetAll) {
      const unit = unitQueue[unitHead++];
      unitPending.delete(unit);
      if (!unit.isConnected) continue;
      if (unit.tagName === "LI") {
        const list = unit.parentElement;
        if (list && LIST_TAGS.has(list.tagName) && !listsSeen.has(list)) {
          listsSeen.add(list);
          pushWrite(writes, decide(list, listDirection(list), ""));
        }
      }
      if (LIST_TAGS.has(unit.tagName)) {
        // Inline items (menus, tag rows): the list itself is the block.
        if (!listsSeen.has(unit)) {
          listsSeen.add(unit);
          pushWrite(writes, decide(unit, listDirection(unit), ""));
        }
        continue;
      }
      const text = unitText(unit);
      const a = D.analyze(text, mode);
      pushWrite(writes, decide(unit, a.dir, text, a));
    }
    if (unitHead > 2048) {
      unitQueue = unitQueue.slice(unitHead);
      unitHead = 0;
    }

    for (const w of writes) {
      if (w.restore) {
        restore(w.el);
        continue;
      }
      if (!apply(w)) return; // breaker tripped: everything was dropped
      if (w.el.firstElementChild && !LIST_TAGS.has(w.el.tagName)) {
        scanTasks.push({ walker: makeWalker(w.el), nested: w.el });
      }
    }

    if (scanTasks.length || unitHead < unitQueue.length) {
      setTimeout(slice, 0);
    } else {
      running = false;
      listsSeen.clear();
    }
  }

  function pushWrite(writes, w) {
    if (w) writes.push(w);
  }

  function takeAll(set) {
    const items = Array.from(set);
    set.clear();
    return items;
  }

  // ---------- finding text and units ----------

  let rtlPage = null;
  function wanted(text) {
    if (D.hasRtl(text)) return true;
    // On a right-to-left page an English block can be the broken one.
    if (rtlPage === null) {
      rtlPage = getComputedStyle(document.body || document.documentElement).direction === "rtl";
    }
    return rtlPage && D.hasLetter(text);
  }

  function makeWalker(root) {
    return document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
      acceptNode(n) {
        if (n.nodeType === Node.TEXT_NODE) return NodeFilter.FILTER_ACCEPT;
        if (n.shadowRoot) adoptShadowRoot(n.shadowRoot);
        if (SKIP_TAGS.has(n.tagName)) {
          if (isField(n) && n.value) judgeField(n);
          return NodeFilter.FILTER_REJECT;
        }
        return NodeFilter.FILTER_SKIP;
      },
    });
  }

  function adoptShadowRoot(root) {
    if (shadowRoots.has(root)) return;
    shadowRoots.add(root);
    if (mode !== "off") observer.observe(root, OBSERVE);
    scanTasks.push({ walker: makeWalker(root), nested: null });
  }

  function addUnit(unit) {
    if (!unit) return;
    enqueue(unit);
    // An inline dir="auto" piece sits inside a block: the block's alignment follows too.
    if (!isBlock(unit)) enqueue(unitOf(unit.parentElement, true));
  }

  function enqueue(unit) {
    if (!unit || unitPending.has(unit)) return;
    unitPending.add(unit);
    unitQueue.push(unit);
  }

  function display(el) {
    let d = styleCache.get(el);
    if (d === undefined) {
      d = getComputedStyle(el).display;
      styleCache.set(el, d);
    }
    return d;
  }

  function isBlock(el) {
    const d = display(el);
    return d !== "inline" && d !== "contents";
  }

  // The element whose direction decides how this text reads: the nearest block,
  // or an inline element the site marked dir="auto" (Twitter/WhatsApp style).
  function unitOf(el, blocksOnly) {
    while (el) {
      if (el === document.body || el === document.documentElement) return null;
      if (SKIP_TAGS.has(el.tagName)) return null;
      if (el.isContentEditable) return null; // editors: stylesheet only
      if (el.hasAttribute(MARK)) return el;
      if (!blocksOnly && el.getAttribute("dir") === "auto") return el;
      if (isBlock(el)) return el;
      el = el.parentElement;
    }
    return null;
  }

  // Text that belongs to this unit: its own text and inline children, not
  // nested blocks or code. Links and emails are dropped inside detect.js.
  function unitText(root) {
    let out = "";
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
      acceptNode(n) {
        if (n.nodeType === Node.TEXT_NODE) return NodeFilter.FILTER_ACCEPT;
        if (SKIP_TAGS.has(n.tagName)) return NodeFilter.FILTER_REJECT;
        if (!INLINE_TAGS.has(n.tagName) && isBlock(n)) return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_SKIP;
      },
    });
    let n;
    while ((n = walker.nextNode())) {
      out += n.data + " ";
      if (out.length >= D.MAX_CHARS) break;
    }
    return out;
  }

  // A list takes the direction most of its items have, so the bullets of all
  // items stay on one side; items inherit it. In a right-to-left list, items
  // that are just an English name or two do not vote (same rule as blocks).
  function listDirection(list) {
    const rtlList = getComputedStyle(list).direction === "rtl";
    let rtl = 0;
    let ltr = 0;
    let first = null;
    for (const li of list.children) {
      if (li.tagName !== "LI") continue;
      const a = D.analyze(unitText(li), mode);
      const d = a.dir === "ltr" && rtlList && a.ltr < MIN_LTR_WORDS ? null : a.dir;
      if (!d) continue;
      if (!first) first = d;
      if (d === "rtl") rtl++;
      else ltr++;
    }
    if (rtl === ltr) return first;
    return rtl > ltr ? "rtl" : "ltr";
  }

  // ---------- deciding and applying ----------

  function siteDecided(el) {
    const d = el.getAttribute("dir");
    return (d === "rtl" || d === "ltr") && !el.hasAttribute(MARK);
  }

  // Reads only. Returns what to write, or null when the element is fine as it is.
  // a: word counts of the text; lists and typing fields pass none (no minimum).
  function decide(el, want, text, a) {
    if (siteDecided(el)) return null;
    const marked = el.hasAttribute(MARK);
    if (!want) return marked ? { el, restore: true } : null;
    let natural;
    let align;
    if (marked) {
      natural = naturalOf(el, text);
    } else {
      const cs = getComputedStyle(el);
      natural = cs.direction;
      align = cs.textAlign;
    }
    if (want === natural || (a && !worthChanging(a, want, natural, text))) {
      return marked ? { el, restore: true } : null;
    }
    if (marked && el.getAttribute(MARK) === want && el.getAttribute("dir") === want) return null;
    return { el, want, marked, natural, align, block: isBlock(el) };
  }

  // Only change what is really broken. A lone Arabic word on an English page,
  // or an English name on an Arabic page, already reads correctly; flipping it
  // would only make menus and tables ragged.
  function worthChanging(a, want, natural, text) {
    if (want === "ltr" && natural === "rtl") return a.ltr >= MIN_LTR_WORDS;
    if (want === "rtl" && natural === "ltr") return a.rtl >= 2 || a.ltr > 0 || NEUTRAL_RE.test(text);
    return true;
  }

  // What the page would show without us. A site dir="auto" follows the first
  // letter of the current text, so it is worked out again each time.
  function naturalOf(el, text) {
    if (el.getAttribute(ORIG) === "auto") {
      const first = D.analyze(text).first;
      if (first) return first;
      return el.parentElement ? getComputedStyle(el.parentElement).direction : "ltr";
    }
    return naturalDir.get(el);
  }

  // Returns false when the circuit breaker tripped and nothing may be written.
  function apply(w) {
    const el = w.el;
    if (w.marked) {
      if (!countRewrite()) return false;
    } else {
      naturalDir.set(el, w.natural);
      naturalAlign.set(el, w.align);
      if (el.hasAttribute("dir")) el.setAttribute(ORIG, el.getAttribute("dir"));
    }
    el.setAttribute("dir", w.want);
    el.setAttribute(MARK, w.want);

    // dir changes "start" alignment by itself; a site that forced left (or right)
    // would keep Arabic glued to the wrong side, so flip that explicit alignment.
    const align = naturalAlign.get(el) || "";
    let flip = null;
    if (w.want === "rtl" && /(^|-)left$/.test(align)) flip = "right";
    else if (w.want === "ltr" && /(^|-)right$/.test(align)) flip = "left";
    if (flip && w.block) el.setAttribute(ALIGN, flip);
    else el.removeAttribute(ALIGN);
    return true;
  }

  function restore(el) {
    if (el.hasAttribute(ORIG)) el.setAttribute("dir", el.getAttribute(ORIG));
    else el.removeAttribute("dir");
    el.removeAttribute(MARK);
    el.removeAttribute(ORIG);
    el.removeAttribute(ALIGN);
    naturalDir.delete(el);
    naturalAlign.delete(el);
  }

  // ---------- typing fields ----------

  function isField(el) {
    if (el.tagName === "TEXTAREA") return true;
    if (el.tagName !== "INPUT") return false;
    return el.type === "text" || el.type === "search";
  }

  function onFieldEvent(e) {
    const target = e.composedPath ? e.composedPath()[0] : e.target;
    if (target && target.nodeType === Node.ELEMENT_NODE && isField(target)) judgeField(target);
  }

  // Inputs and textareas follow what is typed, with the same word rule as the
  // page. Only the dir attribute changes: no unicode-bidi, so the cursor is safe.
  function judgeField(el) {
    if (mode === "off" || Date.now() < pausedUntil) return;
    const w = decide(el, D.directionOf(el.value, mode), el.value);
    if (!w) return;
    if (w.restore) restore(el);
    else apply(w);
  }

  // ---------- circuit breaker ----------

  function countRewrite() {
    const now = Date.now();
    rewrites.push(now);
    while (rewrites.length && now - rewrites[0] > BREAKER_WINDOW_MS) rewrites.shift();
    if (rewrites.length < BREAKER_MAX_REWRITES) return true;
    rewrites = [];
    trips++;
    dropWork();
    running = false;
    if (trips >= BREAKER_MAX_TRIPS) {
      pageStopped = true;
      mode = "off";
      stop();
      document.documentElement.classList.add(ROOT_PAUSED);
      console.warn("[RTL Fixer] stopped on this page: it keeps rewriting the text we fix. Reload to try again.");
    } else {
      pausedUntil = now + BREAKER_PAUSE_MS;
      console.warn("[RTL Fixer] paused for 5 s: this page keeps rewriting the text we fix.");
      setTimeout(() => {
        if (mode === "off") return;
        pendingScan.add(document.documentElement);
        schedule(false);
      }, BREAKER_PAUSE_MS + 50);
    }
    return false;
  }
})();
