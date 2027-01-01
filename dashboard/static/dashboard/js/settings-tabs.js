// Settings page tabs (FR-SET-07's page was one long scroll through every
// group at once): purely a client-side show/hide — every field from every
// tab still lives in the one <form>, so Save/Reset still submit all of
// them no matter which tab happens to be open. The active tab is
// remembered in localStorage so it survives a Save/Reset redirect back to
// this same page.
(function () {
  const STORAGE_KEY = "goldbot_settings_tab";
  const panels = document.querySelectorAll(".tab-panel");
  const buttons = document.querySelectorAll(".tab-bar [data-tab]");
  if (!panels.length || !buttons.length) return;

  function showTab(tabKey) {
    panels.forEach((panel) => panel.classList.toggle("active", panel.dataset.tab === tabKey));
    buttons.forEach((button) => button.classList.toggle("active", button.dataset.tab === tabKey));
    window.localStorage.setItem(STORAGE_KEY, tabKey);
  }

  buttons.forEach((button) => {
    button.addEventListener("click", () => showTab(button.dataset.tab));
  });

  const saved = window.localStorage.getItem(STORAGE_KEY);
  const savedIsValid = saved && Array.from(buttons).some((button) => button.dataset.tab === saved);
  showTab(savedIsValid ? saved : buttons[0].dataset.tab);
})();
