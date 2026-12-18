document.addEventListener("DOMContentLoaded", () => {
  const picker = document.getElementById("hc-slot-picker");
  if (!picker) return;

  const doctorId = picker.dataset.doctorId;
  let currentDate = picker.dataset.selectedDate;
  let selectedSlotId = null;

  const slotsGrid = document.getElementById("hc-slots-grid");
  const rulerEl = document.getElementById("hc-live-ruler");
  const dateLabelEl = document.getElementById("hc-date-label");
  const openCountEl = document.getElementById("hc-open-count");
  const chosenSummaryEl = document.getElementById("hc-chosen-summary");
  const continueBtn = document.getElementById("hc-continue-btn");
  const hiddenSlotInput = document.getElementById("hc-selected-slot-id");

  const renderSlots = (data) => {
    if (dateLabelEl) dateLabelEl.textContent = data.date_label;
    if (openCountEl) openCountEl.textContent = `${data.open_count} open`;

    if (rulerEl) {
      rulerEl.innerHTML = data.ruler_bars
        .map((b) => {
          const st = selectedSlotId && b.state === "selected" ? "selected" : b.state;
          return `<span class="hc-ruler-bar ${b.hour ? "is-hour" : ""} is-${st}"></span>`;
        })
        .join("");
    }

    if (!slotsGrid) return;
    if (!data.slots.length) {
      slotsGrid.innerHTML = '<div class="col-12 text-muted small">No slots available on this date.</div>';
      return;
    }

    slotsGrid.innerHTML = data.slots
      .map((s) => {
        const isSelected = String(s.id) === String(selectedSlotId);
        const cls = isSelected ? "is-selected" : `is-${s.state}`;
        const disabled = s.state !== "open" ? "disabled" : "";
        return `<div class="col-4 col-md-3">
          <button type="button" class="hc-slot-btn w-100 ${cls}" data-slot-id="${s.id}" data-slot-label="${s.label}" ${disabled}>${s.start_time}</button>
        </div>`;
      })
      .join("");

    slotsGrid.querySelectorAll(".hc-slot-btn.is-open, .hc-slot-btn.is-selected").forEach((btn) => {
      btn.addEventListener("click", () => {
        selectedSlotId = btn.dataset.slotId;
        if (hiddenSlotInput) hiddenSlotInput.value = selectedSlotId;
        if (chosenSummaryEl) chosenSummaryEl.textContent = `${data.date_label}, ${btn.dataset.slotLabel}`;
        if (continueBtn) continueBtn.disabled = false;
        slotsGrid.querySelectorAll(".hc-slot-btn").forEach((b) => {
          if (b.dataset.slotId === selectedSlotId) {
            b.classList.remove("is-open");
            b.classList.add("is-selected");
          } else if (!b.disabled) {
            b.classList.remove("is-selected");
            b.classList.add("is-open");
          }
        });
      });
    });
  };

  const fetchSlots = async () => {
    try {
      const resp = await fetch(`/api/doctors/${doctorId}/slots/?date=${encodeURIComponent(currentDate)}`);
      if (!resp.ok) return;
      const data = await resp.json();
      renderSlots(data);
    } catch (err) {
      // Ignore transient network errors during polling
    }
  };

  document.querySelectorAll("[data-date-pill]").forEach((pill) => {
    pill.addEventListener("click", () => {
      document.querySelectorAll("[data-date-pill]").forEach((p) => p.classList.remove("btn-hc-primary"));
      pill.classList.add("btn-hc-primary");
      currentDate = pill.dataset.datePill;
      selectedSlotId = null;
      if (continueBtn) continueBtn.disabled = true;
      fetchSlots();
    });
  });

  fetchSlots();
  setInterval(() => {
    if (!document.hidden) fetchSlots();
  }, 30000);
});
