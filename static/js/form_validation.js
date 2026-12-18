document.addEventListener("DOMContentLoaded", () => {
  const emailInput = document.querySelector("[data-check-unique='email']");
  const mobileInput = document.querySelector("[data-check-unique='mobile']");

  const attachUniqueCheck = (input, field) => {
    if (!input) return;
    let timer = null;
    const feedbackEl = document.getElementById(`${field}-live-feedback`);
    input.addEventListener("input", () => {
      clearTimeout(timer);
      const val = input.value.trim();
      if (!val) {
        if (feedbackEl) feedbackEl.textContent = "";
        return;
      }
      timer = setTimeout(async () => {
        try {
          const resp = await fetch(`/api/check-unique/?${field}=${encodeURIComponent(val)}`);
          const data = await resp.json();
          if (feedbackEl) {
            if (data.exists) {
              feedbackEl.textContent = data.message || `This ${field} is already registered.`;
              feedbackEl.className = "small text-danger mt-1";
              input.classList.add("is-invalid");
            } else {
              feedbackEl.textContent = "Available.";
              feedbackEl.className = "small text-success mt-1";
              input.classList.remove("is-invalid");
            }
          }
        } catch (err) {
          // Non-blocking fallback to server validation
        }
      }, 300);
    });
  };

  attachUniqueCheck(emailInput, "email");
  attachUniqueCheck(mobileInput, "mobile");

  // Role selector tabs on Sign-In page
  const roleTabs = document.querySelectorAll("[data-role-tab]");
  const roleHidden = document.getElementById("id_selected_role");
  roleTabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      roleTabs.forEach((t) => t.classList.remove("active", "btn-hc-primary"));
      tab.classList.add("active", "btn-hc-primary");
      if (roleHidden) roleHidden.value = tab.dataset.roleTab;
    });
  });
});
