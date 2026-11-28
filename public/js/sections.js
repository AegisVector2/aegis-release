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
    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries
          .filter((e) => e.isIntersecting)
          .sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
        if (visible?.target.id) setActiveSection(visible.target.id);
      },
      { threshold: [0.5, 0.75] }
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
