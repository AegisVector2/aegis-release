(() => {
  function initTabs(container) {
    const triggers = Array.from(container.querySelectorAll("[data-tab-trigger]"));
    const panels = Array.from(container.querySelectorAll("[data-tab-panel]"));

    function activate(id) {
      triggers.forEach((t) => {
        const active = t.dataset.tabTrigger === id;
        t.classList.toggle("is-active", active);
        t.setAttribute("aria-selected", String(active));
      });
      panels.forEach((p) => {
        p.toggleAttribute("hidden", p.dataset.tabPanel !== id);
      });
    }

    triggers.forEach((t) => t.addEventListener("click", () => activate(t.dataset.tabTrigger)));

    const initial =
      triggers.find((t) => t.classList.contains("is-active"))?.dataset.tabTrigger ??
      triggers[0]?.dataset.tabTrigger;
    if (initial) activate(initial);
  }

  document.querySelectorAll("[data-tabs]").forEach(initTabs);
})();
