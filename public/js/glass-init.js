import { createGlass } from "./liquid-glass.js";

// Feature/preference gate — when any of these fail, we simply don't call
// createGlass at all, leaving the plain CSS frosted-blur (liquid-glass.css +
// components.css) as the entire visual treatment. That's the fallback; no
// separate fallback code path needed.
const supportsDisplacement = typeof SVGFEDisplacementMapElement !== "undefined";
const reducedTransparency =
  typeof matchMedia === "function" && matchMedia("(prefers-reduced-transparency: reduce)").matches;
const reducedMotion =
  typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

function glassEnabled() {
  return supportsDisplacement && !reducedTransparency;
}

function applyGlass(el, options) {
  if (!el) return;
  const glass = createGlass(el, {
    fit: true,
    radius: 999,
    refraction: 12,
    bezel: 0.5,
    chroma: reducedMotion ? 0 : 0.08,
    specular: 0.5,
    specularWidth: 1.5,
    lightAngle: -120,
    ...options,
  });

  if ("IntersectionObserver" in window) {
    const io = new IntersectionObserver(
      (entries) => entries.forEach((entry) => glass.update({ hidden: !entry.isIntersecting })),
      { threshold: 0 }
    );
    io.observe(el);
  }

  return glass;
}

if (glassEnabled()) {
  document.querySelectorAll(".glass-nav").forEach((el) => applyGlass(el, { refraction: 14 }));
  document.querySelectorAll(".segmented-control").forEach((el) => applyGlass(el));
}
