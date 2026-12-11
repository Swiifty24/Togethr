/* Onboarding: 3-step wizard for the shared preference questions. */
(function () {
  "use strict";

  var form = document.querySelector("[data-onboarding]");
  if (!form) return;

  var steps = Array.prototype.slice.call(form.querySelectorAll("[data-step]"));
  var names = Array.prototype.slice.call(form.querySelectorAll("[data-step-name]"));
  var count = form.querySelector("[data-step-count]");
  var bar = form.querySelector("[data-step-bar]");
  var next = form.querySelector("[data-step-next]");
  var back = form.querySelector("[data-step-back]");
  var total = Number(form.dataset.totalSteps || steps.length);
  var current = Number(form.dataset.startStep || 1);

  function show(step) {
    current = Math.min(Math.max(step, 1), total);
    steps.forEach(function (section) {
      section.hidden = Number(section.dataset.step) !== current;
    });
    names.forEach(function (item) {
      var active = Number(item.dataset.stepName) === current;
      item.classList.toggle("is-active", active);
      if (active) item.setAttribute("aria-current", "step");
      else item.removeAttribute("aria-current");
    });
    if (count) count.textContent = "Step " + current + " of " + total;
    if (bar) bar.style.width = (current / total) * 100 + "%";
    var progress = form.querySelector("[data-step-progress]");
    if (progress) progress.setAttribute("aria-valuenow", String(current));
    if (next) {
      next.value = String(current);
      next.textContent = current === total ? "Finish" : "Continue";
    }
    if (back) back.hidden = current === 1;
  }

  form.addEventListener("click", function (event) {
    if (event.target.closest("[data-step-back]")) {
      event.preventDefault();
      show(current - 1);
    }
  });

  // Keep other steps' submit buttons out of the POST (JS-only button is shared).
  // Limit the interest cards to 5 selected; the server validates again.
  var boxes = Array.prototype.slice.call(form.querySelectorAll("[data-interest-box]"));
  var counter = form.querySelector("[data-interest-count]");
  function refresh() {
    var chosen = boxes.filter(function (box) { return box.checked; }).length;
    boxes.forEach(function (box) { box.disabled = !box.checked && chosen >= 5; });
    if (counter) counter.textContent = chosen + " of 5 selected";
  }
  boxes.forEach(function (box) { box.addEventListener("change", refresh); });
  refresh();

  show(current);
})();
