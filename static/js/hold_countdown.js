document.addEventListener("DOMContentLoaded", () => {
  const timerEl = document.getElementById("hc-hold-timer");
  if (!timerEl) return;

  let remaining = parseInt(timerEl.dataset.seconds || "0", 10);
  const expiredBanner = document.getElementById("hc-hold-expired-banner");
  const payBtn = document.getElementById("hc-pay-submit-btn");

  const render = () => {
    const mins = Math.floor(Math.max(0, remaining) / 60);
    const secs = Math.max(0, remaining) % 60;
    timerEl.textContent = `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
    if (remaining <= 0) {
      if (expiredBanner) expiredBanner.classList.remove("d-none");
      if (payBtn) payBtn.disabled = true;
    }
  };

  render();
  const interval = setInterval(() => {
    remaining -= 1;
    render();
    if (remaining <= 0) clearInterval(interval);
  }, 1000);
});
