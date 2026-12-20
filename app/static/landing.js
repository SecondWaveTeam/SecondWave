/**
 * Second Wave landing & privacy interactions (Vanilla JS).
 * In-memory theme toggle and accessible 3-mode ARIA tablist (no persistent browser storage).
 */
(() => {
  "use strict";

  const root = document.documentElement;
  const metaThemeColor = document.getElementById("meta-theme-color");
  const btnThemeToggle = document.getElementById("btn-theme-toggle");

  let currentTheme = root.getAttribute("data-theme") === "dark" ? "dark" : "light";

  const syncThemedScreenshots = (theme) => {
    const attr = theme === "dark" ? "data-dark" : "data-light";
    for (const source of document.querySelectorAll("source[data-light][data-dark]")) {
      const nextSrcset = source.getAttribute(attr);
      if (nextSrcset && source.getAttribute("srcset") !== nextSrcset) {
        source.setAttribute("srcset", nextSrcset);
      }
    }
    for (const img of document.querySelectorAll("img[data-light][data-dark]")) {
      const nextSrc = img.getAttribute(attr);
      if (nextSrc && img.getAttribute("src") !== nextSrc) {
        img.setAttribute("src", nextSrc);
      }
    }
  };

  const syncInternalThemeLinks = (theme) => {
    for (const anchor of document.querySelectorAll("a[href]")) {
      const rawHref = anchor.getAttribute("href");
      if (!rawHref || rawHref.startsWith("#")) continue;
      if (/^[a-zA-Z][a-zA-Z0-9+.-]*:/.test(rawHref) || rawHref.startsWith("//")) continue;
      let parsed;
      try {
        parsed = new URL(rawHref, window.location.origin);
      } catch (_err) {
        continue;
      }
      if (parsed.origin !== window.location.origin) continue;
      if (parsed.pathname !== "/" && parsed.pathname !== "/app" && parsed.pathname !== "/privacy") {
        continue;
      }
      if (theme === "dark") {
        parsed.searchParams.set("theme", "dark");
      } else {
        parsed.searchParams.delete("theme");
      }
      const nextHref = `${parsed.pathname}${parsed.search}${parsed.hash}`;
      if (rawHref !== nextHref) {
        anchor.setAttribute("href", nextHref);
      }
    }
  };

  const applyTheme = (nextTheme) => {
    currentTheme = nextTheme;
    root.setAttribute("data-theme-switching", "");
    root.setAttribute("data-theme", nextTheme);
    syncThemedScreenshots(nextTheme);
    syncInternalThemeLinks(nextTheme);
    if (metaThemeColor) {
      metaThemeColor.setAttribute("content", nextTheme === "dark" ? "#11100f" : "#fdfcfc");
    }
    if (btnThemeToggle) {
      btnThemeToggle.setAttribute(
        "aria-label",
        nextTheme === "light" ? "Включить тёмную тему" : "Включить светлую тему"
      );
    }
    window.requestAnimationFrame(() => {
      window.requestAnimationFrame(() => {
        root.removeAttribute("data-theme-switching");
      });
    });
  };

  const queryTheme = new URLSearchParams(window.location.search).get("theme");
  if (queryTheme === "dark") {
    applyTheme("dark");
  } else {
    syncThemedScreenshots(currentTheme);
    syncInternalThemeLinks(currentTheme);
  }

  if (btnThemeToggle) {
    btnThemeToggle.addEventListener("click", () => {
      applyTheme(currentTheme === "light" ? "dark" : "light");
    });
  }

  const tablist = document.getElementById("mode-tablist");
  if (!tablist) return;

  const tabs = Array.from(tablist.querySelectorAll('[role="tab"]'));
  const panels = Array.from(document.querySelectorAll('[data-mode-panel]'));

  const activateTab = (nextTab, { focus = false } = {}) => {
    const modeId = nextTab.getAttribute("data-mode");
    for (const tab of tabs) {
      const isSelected = tab === nextTab;
      tab.classList.toggle("active", isSelected);
      tab.setAttribute("aria-selected", String(isSelected));
      tab.setAttribute("tabindex", isSelected ? "0" : "-1");
    }
    for (const panel of panels) {
      const matches = panel.getAttribute("data-mode-panel") === modeId;
      panel.classList.toggle("hidden", !matches);
    }
    if (focus) {
      nextTab.focus();
    }
  };

  for (const tab of tabs) {
    tab.addEventListener("click", () => {
      activateTab(tab, { focus: false });
    });

    tab.addEventListener("keydown", (event) => {
      const currentIndex = tabs.indexOf(tab);
      if (currentIndex === -1) return;

      let nextIndex = -1;
      if (event.key === "ArrowRight") {
        nextIndex = (currentIndex + 1) % tabs.length;
      } else if (event.key === "ArrowLeft") {
        nextIndex = (currentIndex - 1 + tabs.length) % tabs.length;
      } else if (event.key === "Home") {
        nextIndex = 0;
      } else if (event.key === "End") {
        nextIndex = tabs.length - 1;
      }

      if (nextIndex !== -1) {
        event.preventDefault();
        activateTab(tabs[nextIndex], { focus: true });
      }
    });
  }
})();
