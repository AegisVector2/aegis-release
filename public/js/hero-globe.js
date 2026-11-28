(() => {
  const hero = document.querySelector(".hero");
  const container = document.getElementById("hero-globe");
  if (!hero || !container || typeof maplibregl === "undefined") return;

  // Roughly central Europe — Aegis Vector's coverage area.
  const EUROPE_CENTER = [15, 49];
  const ZOOM_IN = 3.4; // "entered" state — Europe readable
  const ZOOM_OUT = 0.6; // "scrolled past" state — full globe visible
  const ENTRANCE_MS = 2600;

  const reduceMotion = window.matchMedia(
    "(prefers-reduced-motion: reduce)"
  ).matches;

  let map;
  try {
    map = new maplibregl.Map({
      container,
      style: "https://tiles.openfreemap.org/styles/liberty",
      center: EUROPE_CENTER,
      zoom: reduceMotion ? ZOOM_IN : ZOOM_OUT,
      bearing: 0,
      pitch: 0,
      interactive: false,
      attributionControl: { compact: true },
    });
  } catch (err) {
    console.error("Hero globe failed to initialise", err);
    return;
  }

  map.on("style.load", () => {
    map.setProjection({ type: "globe" });
  });

  map.on("error", (e) => {
    console.error("Hero globe error", e && e.error);
  });

  if (reduceMotion) {
    map.on("load", () => map.jumpTo({ center: EUROPE_CENTER, zoom: ZOOM_IN }));
    window.addEventListener("resize", () => map.resize());
    return;
  }

  let entranceDone = false;
  let ticking = false;

  function applyScrollProgress() {
    ticking = false;
    if (!entranceDone) return;
    const rect = hero.getBoundingClientRect();
    const progress = Math.min(1, Math.max(0, -rect.top / (rect.height || 1)));
    const zoom = ZOOM_IN + (ZOOM_OUT - ZOOM_IN) * progress;
    const bearing = progress * -24; // visible rotation as it pulls back
    map.jumpTo({ center: EUROPE_CENTER, zoom, bearing });
  }

  function onScroll() {
    if (ticking) return;
    ticking = true;
    requestAnimationFrame(applyScrollProgress);
  }

  map.on("load", () => {
    map.easeTo({
      zoom: ZOOM_IN,
      duration: ENTRANCE_MS,
      easing: (t) => 1 - Math.pow(1 - t, 3),
    });
    window.setTimeout(() => {
      entranceDone = true;
      applyScrollProgress();
    }, ENTRANCE_MS);
  });

  window.addEventListener("scroll", onScroll, { passive: true });
  window.addEventListener("resize", () => map.resize());
})();
