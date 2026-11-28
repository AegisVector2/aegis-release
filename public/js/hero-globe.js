(() => {
  const hero = document.querySelector(".hero");
  const heroImg = document.querySelector(".hero-media img");
  if (!hero || !heroImg) return;

  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

  const BASE_SCALE = 1.12;
  const MAX_PAN_X = -36; // px, drifts left — reads as the globe continuing to turn
  const MAX_TRANSLATE_Y = 44; // px, slow parallax drift
  const MAX_EXTRA_SCALE = 0.05;

  let ticking = false;

  function update() {
    ticking = false;
    const rect = hero.getBoundingClientRect();
    const progress = Math.min(1, Math.max(0, -rect.top / (rect.height || 1)));

    const panX = progress * MAX_PAN_X;
    const translateY = progress * MAX_TRANSLATE_Y;
    const scale = BASE_SCALE + progress * MAX_EXTRA_SCALE;

    heroImg.style.transform = `translate3d(${panX}px, ${translateY}px, 0) scale(${scale})`;
  }

  function onScroll() {
    if (ticking) return;
    ticking = true;
    requestAnimationFrame(update);
  }

  update();
  window.addEventListener("scroll", onScroll, { passive: true });
})();
