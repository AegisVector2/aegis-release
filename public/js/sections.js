(() => {
  const main = document.getElementById("main");
  if (!main) return;

  const sections = Array.from(main.querySelectorAll(":scope > section"));
  const navLinks = Array.from(
    document.querySelectorAll('.nav-links a[href^="#"], .nav-mobile-panel a[href^="#"]')
  );

  function setActiveSection(id) {
    navLinks.forEach((a) => {
      a.classList.toggle("is-active", a.getAttribute("href") === `#${id}`);
    });
  }

  if ("IntersectionObserver" in window && sections.length) {
    // A thin horizontal band at viewport-center, not "50%+ of the whole
    // section" — the latter can never be satisfied by a section taller
    // than ~2x the viewport (e.g. Solutions, with its commercial grid +
    // pricing tabs), so it would just never activate. Any section crossing
    // this band is "current", regardless of how tall it is.
    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries.find((e) => e.isIntersecting);
        if (visible?.target.id) setActiveSection(visible.target.id);
      },
      { rootMargin: "-45% 0px -45% 0px", threshold: 0 }
    );
    sections.forEach((s) => s.id && observer.observe(s));
  }

  function currentIndex() {
    const scrollPos = window.scrollY + window.innerHeight / 2;
    let idx = 0;
    sections.forEach((s, i) => {
      if (s.offsetTop <= scrollPos) idx = i;
    });
    return idx;
  }

  function goToIndex(i) {
    const clamped = Math.max(0, Math.min(sections.length - 1, i));
    sections[clamped]?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  const isTypingTarget = (el) =>
    el &&
    (el.tagName === "INPUT" ||
      el.tagName === "TEXTAREA" ||
      el.tagName === "SELECT" ||
      el.isContentEditable);

  // Keyboard paging is an optional aid, not the primary navigation model —
  // wheel/trackpad/touch scroll stays completely natural (no hijacking).
  window.addEventListener("keydown", (e) => {
    if (isTypingTarget(document.activeElement)) return;
    if (e.key === "PageDown") {
      e.preventDefault();
      goToIndex(currentIndex() + 1);
    } else if (e.key === "PageUp") {
      e.preventDefault();
      goToIndex(currentIndex() - 1);
    }
  });
})();
