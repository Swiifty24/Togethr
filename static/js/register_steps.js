/* Togethr · registration in three steps.
   The page works without this file: all three panels stay visible and the normal
   submit button posts the whole form. This only hides the panels and checks the
   username/email with the server before their step lets you continue. */
(function () {
  "use strict";

  var form = document.querySelector("form[data-register-steps]");
  if (!form) return;

  var steps = Array.prototype.slice.call(form.querySelectorAll("[data-step]"));
  if (steps.length < 2) return;

  var countEl = form.querySelector("[data-step-count]");
  var dots = Array.prototype.slice.call(form.querySelectorAll(".step-dot"));

  var index = parseInt(form.getAttribute("data-start-step"), 10) - 1;
  if (isNaN(index) || index < 0 || index > steps.length - 1) index = 0;

  function noop() {}

  // One checker used for both lookups. The final POST always re-validates.
  function buildChecker(options) {
    var input = options.input;
    var status = options.status;
    var next = options.next;
    if (!input || !status || !options.url || !next) return null;

    var textEl = status.querySelector("[data-status-text]") || status;
    var requestId = 0;
    var lastValue = null;
    var lastData = null;
    var blurTimer = null;

    function setStatus(message, kind) {
      textEl.textContent = message || "";
      status.className = "error-text step-status"
        + (kind ? " is-" + kind : "")
        + (message ? " has-message" : "");
    }

    function render(data) {
      var available = !!data.available;
      setStatus(data.message || "", available ? "ok" : "");
      return available;
    }

    function requestCheck(value) {
      return fetch(options.url + "?" + options.param + "=" + encodeURIComponent(value), {
        headers: { "Accept": "application/json" },
        credentials: "same-origin"
      }).then(function (response) {
        return response.json().then(function (data) {
          return data || {};
        });
      });
    }

    function check(done) {
      var value = (input.value || "").trim();
      if (!value) {
        setStatus(options.emptyText, "");
        done(false);
        return;
      }
      if (navigator.onLine === false) {
        // The shared banner explains why; never start a live check while offline.
        setStatus("You are offline. Reconnect to continue.", "");
        done(false);
        return;
      }
      if (options.formatValid && !options.formatValid(input)) {
        setStatus("Enter a valid email address.", "");
        done(false);
        return;
      }
      if (value === lastValue && lastData) {
        done(render(lastData));
        return;
      }

      var mine = ++requestId;
      setStatus(options.checkingText, "checking");
      requestCheck(value).then(function (data) {
        if (mine !== requestId) { done(false); return; }
        lastValue = value;
        lastData = data;
        done(render(data));
      }).catch(function () {
        if (mine !== requestId) { done(false); return; }
        setStatus(options.failureText, "");
        // Offline or server error: let the user continue, the POST decides.
        done(true);
      });
    }

    function clearBlurTimer() {
      if (blurTimer !== null) { clearTimeout(blurTimer); blurTimer = null; }
    }

    return {
      stepIndex: options.stepIndex,
      onBlur: function () {
        if (!(input.value || "").trim()) return;
        clearBlurTimer();
        if (options.debounce) {
          blurTimer = setTimeout(function () {
            blurTimer = null;
            check(noop);
          }, options.debounce);
        } else {
          check(noop);
        }
      },
      onInput: function () {
        clearBlurTimer();
        lastValue = null;
        lastData = null;
        requestId++;
        setStatus("", "");
      },
      check: function (done) { clearBlurTimer(); check(done); },
      setBusy: function (busy) {
        next.disabled = busy;
        next.textContent = busy ? options.busyText : options.nextText;
      }
    };
  }

  var usernameChecker = buildChecker({
    stepIndex: 0,
    input: form.querySelector("[name='username']"),
    status: form.querySelector("[data-step-status]"),
    url: form.getAttribute("data-check-username-url"),
    next: steps[0].querySelector("[data-step-next]"),
    param: "username",
    emptyText: "Enter a username to continue.",
    checkingText: "Checking whether that username is free…",
    busyText: "Checking…",
    failureText: "We couldn't check that username right now. It will be checked when you submit.",
    nextText: "Next"
  });

  var emailChecker = buildChecker({
    stepIndex: 1,
    input: form.querySelector("[name='email']"),
    status: form.querySelector("[data-email-status]"),
    url: form.getAttribute("data-check-email-url"),
    next: steps[1].querySelector("[data-step-next]"),
    param: "email",
    emptyText: "Enter an email address to continue.",
    checkingText: "Checking...",
    busyText: "Checking...",
    failureText: "Couldn't check the email right now. It will be checked when you submit.",
    nextText: "Next",
    formatValid: function (field) { return field.checkValidity(); },
    debounce: 250
  });

  if (!usernameChecker || !emailChecker) return;
  var checkers = [usernameChecker, emailChecker];
  var pending = false;

  function showStep(next, focus) {
    index = next;
    steps.forEach(function (step, i) {
      step.hidden = i !== index;
      var stepBack = step.querySelector("[data-step-back]");
      var stepNext = step.querySelector("[data-step-next]");
      if (stepBack) stepBack.hidden = i === 0;
      if (stepNext) stepNext.hidden = i === steps.length - 1;
      if (dots[i]) {
        dots[i].classList.toggle("is-active", i === index);
        dots[i].classList.toggle("is-done", i < index);
      }
    });
    if (countEl) countEl.textContent = "Step " + (index + 1) + " of " + steps.length;

    if (focus) {
      var first = steps[index].querySelector("input:not([type='hidden']):not([disabled])");
      if (first) first.focus();
    }
  }

  function goNext() {
    if (pending || index >= steps.length - 1) return;
    var from = index;
    var target = index + 1;
    var checker = checkers[index];
    if (!checker) {
      showStep(target, true);
      return;
    }
    pending = true;
    checker.setBusy(true);
    checker.check(function (available) {
      pending = false;
      checker.setBusy(false);
      if (available && index === from) showStep(target, true);
    });
  }

  // Take over from the no-JS layout.
  form.classList.add("steps-ready");
  showStep(index, false);

  // A rejected POST reopens the step with the error and focuses that field.
  var errorInput = steps[index].querySelector(".has-error .input");
  if (errorInput) errorInput.focus();

  form.addEventListener("click", function (event) {
    var target = event.target;
    var button = target instanceof Element ? target.closest("[data-step-next], [data-step-back]") : null;
    if (!button) return;
    if (button.hasAttribute("data-step-back")) {
      if (index > 0) showStep(index - 1, true);
    } else {
      goNext();
    }
  });

  checkers.forEach(function (checker) {
    checker.input.addEventListener("blur", function () { checker.onBlur(); });
    checker.input.addEventListener("input", function () { checker.onInput(); });
  });

  // Enter moves to the next step instead of submitting a half-filled form.
  form.addEventListener("keydown", function (event) {
    if (event.key !== "Enter") return;
    var tag = event.target && event.target.tagName;
    if (tag === "BUTTON" || tag === "TEXTAREA") return;
    if (index >= steps.length - 1) return;   // last step: let the form submit
    event.preventDefault();
    goNext();
  });
})();
