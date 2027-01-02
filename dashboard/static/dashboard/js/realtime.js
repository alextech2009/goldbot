(function () {
  // Every fragment id the server might send — each page only has some
  // of these in its DOM; a missing one is just never swapped.
  const CONTAINER_IDS = [
    "signal-cards-section", "open-trades-section", "recent-commands-section",
    "recent-signals-section", "active-signals-section", "active-watches-section",
  ];
  const FIELD_TO_CONTAINER = {
    signal_cards: "signal-cards-section",
    open_trades: "open-trades-section",
    recent_commands: "recent-commands-section",
    recent_signals: "recent-signals-section",
    active_signals: "active-signals-section",
    active_watches: "active-watches-section",
  };

  const hasAnyContainer = CONTAINER_IDS.some((id) => document.getElementById(id));
  if (!hasAnyContainer) return; // not on the Trade or Signals page (or a tab without any of these)

  // A <details> a user has opened (e.g. "Why, and what would fix it")
  // shouldn't snap shut under them every few seconds just because the
  // row it's in got swapped — best-effort: remembers which summaries
  // were open, by their text, and re-opens the matching ones after a
  // swap. Good enough for a handful of rows; not meant to survive a
  // symbol/signal actually changing identity.
  function openSummaryTexts(container) {
    return Array.from(container.querySelectorAll("details[open] > summary")).map((s) => s.textContent.trim());
  }

  function reopenMatching(container, openTexts) {
    if (!openTexts.length) return;
    container.querySelectorAll("details > summary").forEach((summary) => {
      if (openTexts.includes(summary.textContent.trim())) {
        summary.parentElement.open = true;
      }
    });
  }

  function swap(id, html) {
    const container = document.getElementById(id);
    if (!container || html === undefined) return;
    const openTexts = openSummaryTexts(container);
    // Each fragment is itself a `<div id="...">` wrapper (so it can also
    // be {% include %}'d directly on first page load) — outerHTML, not
    // innerHTML, so the swap replaces that wrapper instead of nesting a
    // second element with the same id inside the one already there.
    container.outerHTML = html;
    const updated = document.getElementById(id);
    if (updated) reopenMatching(updated, openTexts);
  }

  function connectSocket() {
    const protocol = location.protocol === "https:" ? "wss:" : "ws:";
    const socket = new WebSocket(`${protocol}//${location.host}/ws/trade-signals/`);

    socket.onmessage = (event) => {
      const snapshot = JSON.parse(event.data);
      Object.entries(FIELD_TO_CONTAINER).forEach(([field, id]) => swap(id, snapshot[field]));
    };

    socket.onclose = () => {
      setTimeout(connectSocket, 2000);
    };
  }

  connectSocket();
})();
