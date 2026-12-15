// "Copy for broker": puts the month's orders on the clipboard. The button stays hidden without JavaScript.
for (const button of document.querySelectorAll("[data-copy]")) {
  const label = button.textContent;
  button.hidden = false;
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(button.dataset.copy);
      button.textContent = button.dataset.done;
    } catch {
      button.textContent = button.dataset.failed;  // clipboard needs https; the orders are on the page to copy by hand
    }
    setTimeout(() => { button.textContent = label; }, 2000);
  });
}
