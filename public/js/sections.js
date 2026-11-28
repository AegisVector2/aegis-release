(() => {
  const container = document.getElementById("main");
  if (!container || !container.classList.contains("snap-container")) return;

  const sections = Array.from(container.querySelectorAll(":scope > section"));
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
      { root: container, threshold: [0.5, 0.75] }
    );
    sections.forEach((s) => s.id && observer.observe(s));
  }

  function currentIndex() {
    const scrollPos = container.scrollTop + container.clientHeight / 2;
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

  window.addEventListener("keydown", (e) => {
    if (isTypingTarget(document.activeElement)) return;
    if (e.key === "ArrowDown" || e.key === "PageDown") {
      e.preventDefault();
      goToIndex(currentIndex() + 1);
    } else if (e.key === "ArrowUp" || e.key === "PageUp") {
      e.preventDefault();
      goToIndex(currentIndex() - 1);
    }
  });
})();
