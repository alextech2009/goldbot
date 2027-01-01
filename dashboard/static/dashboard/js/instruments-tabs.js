// Instruments page: pick one symbol, see and edit only its own settings —
// the same client-side show/hide pattern as settings-tabs.js, kept as its
// own file (own storage key, own data attribute) so the two pages' "last
// selected" memory never collides. A symbol added later needs no change
// here: it's just another button/panel pair from the template loop.
(function () {
  const STORAGE_KEY = "goldbot_instruments_symbol";
  const panels = document.querySelectorAll(".instrument-panel");
  const buttons = document.querySelectorAll(".instrument-tab-btn");
  if (!panels.length || !buttons.length) return;

  function showSymbol(symbol) {
    panels.forEach((panel) => panel.classList.toggle("active", panel.dataset.symbol === symbol));
    buttons.forEach((button) => button.classList.toggle("active", button.dataset.symbol === symbol));
    window.localStorage.setItem(STORAGE_KEY, symbol);
  }

  buttons.forEach((button) => {
    button.addEventListener("click", () => showSymbol(button.dataset.symbol));
  });

  const saved = window.localStorage.getItem(STORAGE_KEY);
  const savedIsValid = saved && Array.from(buttons).some((button) => button.dataset.symbol === saved);
  showSymbol(savedIsValid ? saved : buttons[0].dataset.symbol);
})();
