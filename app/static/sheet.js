// The confirm sheet in the monthly session: drag it down (or press Escape) to cancel.
// Without this script the sheet still shows, and its Cancel link does the same.
(() => {
  const sheet = document.querySelector(".sheet"), cancel = sheet && sheet.querySelector(".sheet-cancel");
  if (!cancel) return;
  sheet.focus();
  let y0 = null, dy = 0;
  const end = () => {
    if (y0 === null) return;
    y0 = null; sheet.style.transition = "";
    if (dy > sheet.offsetHeight / 4) { sheet.style.transform = "translateY(100%)"; location.href = cancel.href; }
    else sheet.style.transform = "";
  };
  sheet.addEventListener("touchstart", (e) => { y0 = sheet.scrollTop <= 0 ? e.touches[0].clientY : null; dy = 0; }, { passive: true });
  sheet.addEventListener("touchmove", (e) => {
    if (y0 === null) return;
    dy = Math.max(0, e.touches[0].clientY - y0);
    sheet.style.transition = "none";
    sheet.style.transform = `translateY(${dy}px)`;
  }, { passive: true });
  sheet.addEventListener("touchend", end);
  sheet.addEventListener("touchcancel", end);
  addEventListener("keydown", (e) => { if (e.key === "Escape") location.href = cancel.href; });
})();
