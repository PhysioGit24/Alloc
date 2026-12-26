// Fund pages: drag from the leading screen edge to go back, like a phone app.
// The page follows the finger; let go past a third of the width and it goes to the back link.
(() => {
  const main = document.querySelector("main.swipe-back"), back = document.querySelector(".back-link");
  if (!main || !back) return;
  // The phone version runs in a frame, and iPhones already swipe back there by themselves, so both would go back.
  if (window.frameElement && /Mac OS X/.test(navigator.userAgent)) return;
  const rtl = document.dir === "rtl", EDGE = 24;
  let x0 = null, y0 = 0, dx = 0;
  const reset = () => { x0 = null; main.style.transition = ""; main.style.transform = ""; };
  addEventListener("touchstart", (e) => {
    const t = e.touches[0], fromEdge = rtl ? innerWidth - t.clientX : t.clientX;
    x0 = e.touches.length === 1 && fromEdge < EDGE ? t.clientX : null;
    y0 = t.clientY; dx = 0;
  }, { passive: true });
  addEventListener("touchmove", (e) => {
    if (x0 === null) return;
    const t = e.touches[0];
    dx = Math.max(0, (t.clientX - x0) * (rtl ? -1 : 1));
    if (dx < 10 && Math.abs(t.clientY - y0) > 10) return reset(); // a scroll, not a swipe
    main.style.transition = "none";
    main.style.transform = `translateX(${rtl ? -dx : dx}px)`;
  }, { passive: true });
  addEventListener("touchend", () => {
    if (x0 === null) return;
    if (dx > innerWidth / 3) { x0 = null; back.click(); } else reset();
  });
  addEventListener("touchcancel", reset);
  addEventListener("pageshow", (e) => { if (e.persisted) reset(); }); // coming back via the back-forward cache
})();
