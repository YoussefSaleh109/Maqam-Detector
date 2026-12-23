// Keyboard shortcut: turns the fixer on or off for the site in the active tab.
chrome.commands.onCommand.addListener(async (command) => {
  if (command !== "toggle-site") return;
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!tab || tab.id === undefined) return;

  let status;
  try {
    status = await chrome.tabs.sendMessage(tab.id, { type: "rtlfix:status" });
  } catch (_) {
    return; // browser pages (chrome://, the Web Store) have no content script
  }
  if (!status || !status.host) return;

  const { sites = {} } = await chrome.storage.sync.get({ sites: {} });
  if (sites[status.host] === "off") delete sites[status.host];
  else sites[status.host] = "off";
  await chrome.storage.sync.set({ sites });
});
