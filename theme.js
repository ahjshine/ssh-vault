(() => {
  const themeKey = "ssh-vault-appearance";
  const root = document.documentElement;
  let theme = "system";

  try {
    const stored = localStorage.getItem(themeKey);
    if (stored === "light" || stored === "dark") theme = stored;
  } catch {
    // The current page can still follow the platform preference.
  }

  function applyTheme() {
    if (theme === "system") delete root.dataset.theme;
    else root.dataset.theme = theme;
  }

  applyTheme();

  document.addEventListener("DOMContentLoaded", () => {
    for (const control of document.querySelectorAll("[data-theme-control]")) {
      const select = control.querySelector("[data-theme-select]");
      select.value = theme;
      control.hidden = false;

      select.addEventListener("change", () => {
        theme = select.value;
        applyTheme();

        try {
          if (theme === "system") localStorage.removeItem(themeKey);
          else localStorage.setItem(themeKey, theme);
        } catch {
          // The theme remains applied for this page.
        }
      });
    }
  });
})();
