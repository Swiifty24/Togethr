/* Togethr · shared UI behaviour: mobile nav, sidebar drawer, dismissible alerts, password visibility */
(function () {
  "use strict";

  /* ---- Public header: hamburger menu ---- */
  var navToggle = document.querySelector("[data-nav-toggle]");
  var siteNav = document.getElementById("site-nav");
  function setNav(open) {
    if (!navToggle || !siteNav) return;
    siteNav.classList.toggle("open", open);
    navToggle.setAttribute("aria-expanded", String(open));
  }
  if (navToggle && siteNav) {
    navToggle.addEventListener("click", function () {
      setNav(navToggle.getAttribute("aria-expanded") !== "true");
    });
    siteNav.addEventListener("click", function (e) {
      if (e.target.closest("a")) setNav(false);
    });
  }

  /* ---- App shell: sidebar drawer on tablet/mobile ---- */
  var sidebar = document.getElementById("sidebar");
  var backdrop = document.querySelector(".sidebar-backdrop");
  var menuBtns = document.querySelectorAll("[data-sidebar-toggle]");
  function setSidebar(open) {
    if (!sidebar) return;
    sidebar.classList.toggle("open", open);
    if (backdrop) backdrop.classList.toggle("open", open);
    menuBtns.forEach(function (b) { b.setAttribute("aria-expanded", String(open)); });
    document.body.style.overflow = open ? "hidden" : "";
  }
  menuBtns.forEach(function (b) { b.addEventListener("click", function () { setSidebar(true); }); });
  document.querySelectorAll("[data-sidebar-close]").forEach(function (el) {
    el.addEventListener("click", function () { setSidebar(false); });
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") { setNav(false); setSidebar(false); }
  });
  window.addEventListener("resize", function () {
    if (window.innerWidth > 1024) setSidebar(false);
    if (window.innerWidth > 860) setNav(false);
  });

  /* ---- Dismissible alerts ---- */
  document.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-dismiss]");
    if (!btn) return;
    var alert = btn.closest(".alert");
    if (alert) alert.remove();
  });

  /* ---- Show / hide password ---- */
  document.addEventListener("click", function (e) {
    var btn = e.target.closest("[data-toggle-password]");
    if (!btn) return;
    var input = document.getElementById(btn.getAttribute("data-toggle-password"));
    if (!input) return;
    var show = input.type === "password";
    input.type = show ? "text" : "password";
    btn.setAttribute("aria-pressed", String(show));
    btn.setAttribute("aria-label", show ? "Hide password" : "Show password");
  });

  /* ---- Login prompt: friendly gate for visitors heading to Home ---- */
  var loginOverlay = document.querySelector("[data-login-prompt-overlay]");
  var loginDialog = loginOverlay ? loginOverlay.querySelector("[data-login-prompt-dialog]") : null;
  var loginTrigger = null;
  var loginPreviousOverflow = "";

  function loginFocusables() {
    if (!loginDialog) return [];
    return Array.prototype.slice.call(loginDialog.querySelectorAll(
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled])'
    ));
  }

  function openLoginPrompt(trigger) {
    if (!loginOverlay || !loginDialog) return;
    loginTrigger = trigger || null;
    loginPreviousOverflow = document.body.style.overflow;
    loginOverlay.hidden = false;
    document.body.style.overflow = "hidden";
    var items = loginFocusables();
    (items[0] || loginDialog).focus();
  }

  function closeLoginPrompt() {
    if (!loginOverlay || loginOverlay.hidden) return;
    loginOverlay.hidden = true;
    document.body.style.overflow = loginPreviousOverflow;
    var trigger = loginTrigger;
    loginTrigger = null;
    if (trigger && typeof trigger.focus === "function") trigger.focus();
  }

  document.addEventListener("click", function (e) {
    var trigger = e.target.closest("[data-login-prompt]");
    if (trigger) {
      e.preventDefault();  /* JS-off fallback keeps the real Home href usable */
      openLoginPrompt(trigger);
      return;
    }
    if (e.target.closest("[data-login-prompt-close]")) {
      closeLoginPrompt();
      return;
    }
    if (loginOverlay && e.target === loginOverlay) closeLoginPrompt();
  });

  document.addEventListener("keydown", function (e) {
    if (!loginOverlay || loginOverlay.hidden) return;
    if (e.key === "Escape") {
      e.preventDefault();
      closeLoginPrompt();
      return;
    }
    if (e.key !== "Tab") return;
    var items = loginFocusables();
    if (!items.length) {
      e.preventDefault();
      loginDialog.focus();
      return;
    }
    var first = items[0];
    var last = items[items.length - 1];
    if (e.shiftKey && (document.activeElement === first || document.activeElement === loginDialog)) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first.focus();
    }
  });
})();
