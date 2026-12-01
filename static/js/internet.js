/* Togethr · one connectivity banner for every page.
   Pages only mark the forms/buttons that need the internet with
   data-requires-internet; this file never names a specific page. */
(function () {
  "use strict";

  var banner = document.querySelector("[data-offline-banner]");

  function controls(marked) {
    if (marked.matches("button, input")) return [marked];
    // A marked form disables its submits and any explicitly marked buttons
    // (for example the "Next" buttons that run a live availability check).
    return Array.prototype.slice.call(
      marked.querySelectorAll('[type="submit"], [data-requires-internet]')
    );
  }

  function apply(offline) {
    if (banner) banner.hidden = !offline;
    var marked = document.querySelectorAll("[data-requires-internet]");
    for (var i = 0; i < marked.length; i++) {
      var list = controls(marked[i]);
      for (var j = 0; j < list.length; j++) {
        var button = list[j];
        if (offline) {
          // Remember any pre-existing disabled state (e.g. a resend cooldown).
          if (!button.hasAttribute("data-internet-disabled")) {
            button.setAttribute("data-internet-disabled", button.disabled ? "true" : "false");
          }
          button.disabled = true;
        } else if (button.hasAttribute("data-internet-disabled")) {
          button.disabled = button.getAttribute("data-internet-disabled") === "true";
          button.removeAttribute("data-internet-disabled");
        }
      }
    }
  }

  if (navigator.onLine === false) apply(true);
  window.addEventListener("offline", function () { apply(true); });
  window.addEventListener("online", function () { apply(false); });
})();
