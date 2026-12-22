// Reads a value off a line chart: hover, tap or drag shows the nearest day's amounts
// under the chart. The chart itself is complete without this file.
function readChart(box) {
  const points = JSON.parse(box.dataset.points);
  const svg = box.querySelector("svg");
  const cursor = svg.querySelector(".cursor");
  const readout = box.querySelector(".chart-readout");
  const resting = readout.textContent;
  // On the overview the big amount above follows the finger too.
  const hero = svg.classList.contains("hero-chart") && document.getElementById("hero");
  const heroChange = hero && document.getElementById("hero-change");
  const heroHtml = hero && hero.innerHTML, heroChangeHtml = heroChange && heroChange.innerHTML;

  const show = (event) => {
    const rect = svg.getBoundingClientRect();
    const x = ((event.clientX - rect.left) / rect.width) * svg.viewBox.baseVal.width;
    const near = points.reduce((a, b) => (Math.abs(b.x - x) < Math.abs(a.x - x) ? b : a));
    cursor.setAttribute("x1", near.x);
    cursor.setAttribute("x2", near.x);
    box.classList.add("reading");
    const values = near.values.length === 1
      ? near.values[0].text
      : near.values.map((v) => `${v.name} ${v.text}`).join(" · ");
    readout.textContent = `${near.label}: ${values}`;
    if (hero) {
      hero.textContent = near.values[0].text;
      if (heroChange) heroChange.textContent = near.label;
    }
  };
  const rest = () => {
    box.classList.remove("reading");
    readout.textContent = resting;
    if (hero) {
      hero.innerHTML = heroHtml;
      if (heroChange) heroChange.innerHTML = heroChangeHtml;  // the server's own markup, put back as it was
    }
  };
  svg.addEventListener("pointerdown", show);
  svg.addEventListener("pointermove", show);
  svg.addEventListener("pointerleave", (event) => {
    if (event.pointerType === "mouse") rest(); // after a tap the amount stays readable
  });
  if (hero) svg.addEventListener("pointerup", (event) => { if (event.pointerType !== "mouse") rest(); });
}
document.querySelectorAll(".chart-box").forEach(readChart);
