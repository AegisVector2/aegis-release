(() => {
  const nav = document.querySelector(".glass-nav");
  const navToggle = document.querySelector(".nav-toggle");
  const navMobilePanel = document.querySelector(".nav-mobile-panel");
  const scrollContainer = document.querySelector("#main.snap-container") ?? window;

  if (nav) {
    const scrollTopOf = () =>
      scrollContainer === window ? window.scrollY : scrollContainer.scrollTop;
    const onScroll = () => {
      nav.classList.toggle("is-scrolled", scrollTopOf() > 24);
    };
    onScroll();
    scrollContainer.addEventListener("scroll", onScroll, { passive: true });
  }

  if (navToggle && navMobilePanel) {
    navToggle.addEventListener("click", () => {
      const isOpen = navMobilePanel.classList.toggle("is-open");
      navToggle.setAttribute("aria-expanded", String(isOpen));
    });

    navMobilePanel.querySelectorAll("a").forEach((link) => {
      link.addEventListener("click", () => {
        navMobilePanel.classList.remove("is-open");
        navToggle.setAttribute("aria-expanded", "false");
      });
    });
  }

  const prefersReducedMotion = window.matchMedia(
    "(prefers-reduced-motion: reduce)"
  ).matches;

  const revealTargets = document.querySelectorAll("[data-reveal]");
  const observerRoot = scrollContainer === window ? null : scrollContainer;

  if (prefersReducedMotion || !("IntersectionObserver" in window)) {
    revealTargets.forEach((el) => el.classList.add("is-visible"));
  } else {
    revealTargets.forEach((el) => el.classList.add("is-pending"));

    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.remove("is-pending");
            entry.target.classList.add("is-visible");
            observer.unobserve(entry.target);
          }
        });
      },
      { root: observerRoot, threshold: 0.15, rootMargin: "0px 0px -40px 0px" }
    );

    revealTargets.forEach((el) => observer.observe(el));
  }
})();
