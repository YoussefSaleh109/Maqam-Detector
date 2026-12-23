// Popup: global switch, per-site mode, live status from the page.
(async function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const enabledEl = $("enabled");
  const hostEl = $("host");
  const modeHint = $("mode-hint");
  const statusEl = $("status");
  const radios = Array.from(document.querySelectorAll('input[name="mode"]'));

  const MODE_HINTS = {
    auto: "Each block gets the direction of the language most of it is written in.",
    force: "Any block with an Arabic word is shown right-to-left.",
    off: "This site is shown as its authors made it.",
  };

  let host = null;
  let tabId = null;

  function setStatus(text, warn) {
    statusEl.textContent = text;
    statusEl.classList.toggle("warn", Boolean(warn));
  }

  async function activeTabId() {
    // ?tabId= lets the browser tests open this page in a normal tab.
    const fromQuery = new URLSearchParams(location.search).get("tabId");
    if (fromQuery) return Number(fromQuery);
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    return tab ? tab.id : null;
  }

  async function pageStatus() {
    if (tabId === null) return null;
    try {
      return await chrome.tabs.sendMessage(tabId, { type: "rtlfix:status" });
    } catch (_) {
      return null;
    }
  }

  function renderStatus(st, settings) {
    if (!st) {
      setStatus("Browsers do not let extensions change this page.", false);
      return;
    }
    if (st.stopped) {
      setStatus("Stopped on this page: it kept rewriting the text we fixed. Reload the page to try again.", true);
    } else if (st.paused) {
      setStatus("Paused for a few seconds: this page is rewriting the text we fixed.", true);
    } else if (!settings.enabled) {
      setStatus("Paused on all sites.", false);
    } else if (st.mode === "off") {
      setStatus("Off on this site.", false);
    } else if (st.fixed === 0) {
      setStatus("Nothing to fix on this page right now.", false);
    } else {
      setStatus(`${st.fixed} ${st.fixed === 1 ? "block" : "blocks"} fixed on this page.`, false);
    }
  }

  async function refresh() {
    const settings = await chrome.storage.sync.get({ enabled: true, sites: {} });
    const st = await pageStatus();
    enabledEl.checked = settings.enabled;
    enabledEl.disabled = false;

    if (st && st.host) {
      host = st.host;
      hostEl.textContent = host;
      hostEl.title = host;
      const mode = settings.sites[host] || "auto";
      for (const r of radios) {
        r.checked = r.value === mode;
        r.disabled = !settings.enabled;
      }
      modeHint.textContent = settings.enabled ? MODE_HINTS[mode] : "Turn on the switch above to choose a mode for this site.";
    } else {
      hostEl.textContent = "Not available";
      for (const r of radios) r.disabled = true;
      modeHint.textContent = "Open a normal web page to use RTL Fixer there.";
    }
    renderStatus(st, settings);
  }

  async function save(change, busyEls) {
    busyEls.forEach((el) => (el.disabled = true));
    try {
      await change();
      // Give the page a moment to apply the change before reading its status.
      await new Promise((r) => setTimeout(r, 250));
    } catch (err) {
      setStatus("Could not save the setting. Try again.", true);
      console.error(err);
    }
    await refresh();
  }

  enabledEl.addEventListener("change", () => {
    const on = enabledEl.checked;
    save(() => chrome.storage.sync.set({ enabled: on }), [enabledEl, ...radios]);
  });

  for (const r of radios) {
    r.addEventListener("change", () => {
      if (!r.checked || !host) return;
      const mode = r.value;
      save(async () => {
        const { sites = {} } = await chrome.storage.sync.get({ sites: {} });
        if (mode === "auto") delete sites[host];
        else sites[host] = mode;
        await chrome.storage.sync.set({ sites });
      }, [enabledEl, ...radios]);
    });
  }

  const commands = await chrome.commands.getAll();
  const toggle = commands.find((c) => c.name === "toggle-site");
  if (toggle && toggle.shortcut) {
    const keys = toggle.shortcut.split("+").map((k) => `<kbd>${k}</kbd>`).join(" + ");
    $("shortcut").innerHTML = `${keys} turns this site on or off.`;
  } else {
    $("shortcut").textContent = "Set a shortcut in chrome://extensions/shortcuts.";
  }

  tabId = await activeTabId();
  await refresh();
})();
