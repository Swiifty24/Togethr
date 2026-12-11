// Home search autocomplete: suggestions + interest/recent chips, safe DOM.
// Server returns plain strings; nothing personal besides your own data.
(function () {
  "use strict";

  var root = document.getElementById("search-suggest");
  var input = document.getElementById("f-q");
  var listbox = document.getElementById("search-suggestions");
  if (!root || !input || !listbox) return;

  var endpoint = root.getAttribute("data-endpoint") || "";
  var form = root.closest("form");
  var STORAGE_KEY = "togethr_recent_searches";
  var MAX = 5;
  var DEBOUNCE_MS = 250;
  var timer = null;
  var requestSeq = 0;

  function hide() {
    listbox.hidden = true;
    listbox.textContent = ""; // safe: no innerHTML anywhere
    input.setAttribute("aria-expanded", "false");
  }

  function show() {
    listbox.hidden = false;
    input.setAttribute("aria-expanded", "true");
  }

  // ---- Local recent searches (guarded; private to this browser) ----
  function recentSearches() {
    try {
      var raw = window.localStorage.getItem(STORAGE_KEY);
      var data = JSON.parse(raw || "[]");
      if (!Array.isArray(data)) return [];
      return data.filter(function (v) { return typeof v === "string"; }).slice(0, MAX);
    } catch (e) { return []; }
  }

  function saveRecent(value) {
    value = (value || "").trim();
    if (!value) return;
    try {
      var list = recentSearches().filter(function (v) {
        return v.toLowerCase() !== value.toLowerCase();
      });
      list.unshift(value);
      list = list.slice(0, MAX);
      window.localStorage.setItem(STORAGE_KEY, JSON.stringify(list));
    } catch (e) { /* storage unavailable; never break the page */ }
  }

  function clearRecent() {
    try { window.localStorage.removeItem(STORAGE_KEY); } catch (e) { /* ignore */ }
  }

  // ---- Own interests (server-rendered, own profile only) ----
  function userInterests() {
    try {
      var data = JSON.parse(root.getAttribute("data-user-interests") || "[]");
      if (!Array.isArray(data)) return [];
      return data.slice(0, MAX).filter(function (item) {
        return item && typeof item.name === "string";
      });
    } catch (e) { return []; }
  }

  // ---- Rendering (textContent only) ----
  function makeButton(className, text, onChoose, role) {
    var button = document.createElement("button");
    button.type = "button";
    button.className = className;
    button.textContent = text;
    if (role) button.setAttribute("role", role);
    button.addEventListener("mousedown", function (event) { event.preventDefault(); });
    button.addEventListener("click", function (event) {
      event.preventDefault();
      event.stopPropagation();
      onChoose();
    });
    return button;
  }

  function choose(value) {
    input.value = value;
    saveRecent(value);
    hide();
    if (form) {
      if (typeof form.requestSubmit === "function") form.requestSubmit();
      else form.submit();
    }
  }

  function chipRow(label, chips, extra) {
    var row = document.createElement("div");
    row.className = "search-chips";
    var heading = document.createElement("p");
    heading.className = "search-chips-label";
    heading.textContent = label;
    row.appendChild(heading);
    chips.forEach(function (chipText) {
      row.appendChild(makeButton("search-chip", chipText, function () { choose(chipText); }));
    });
    if (extra) row.appendChild(extra);
    return row;
  }

  // Focus + empty query: own interest chips + recent searches.
  function renderFocus() {
    listbox.textContent = "";
    var interests = userInterests();
    var recent = recentSearches();

    if (interests.length) {
      listbox.appendChild(chipRow("From your interests", interests.map(function (item) {
        return item.name;
      })));
    }
    if (recent.length) {
      var clear = document.createElement("a");
      clear.href = "#";
      clear.className = "search-clear";
      clear.textContent = "clear";
      clear.addEventListener("mousedown", function (event) { event.preventDefault(); });
      clear.addEventListener("click", function (event) {
        event.preventDefault();
        event.stopPropagation();
        clearRecent();
        renderFocus();
      });
      listbox.appendChild(chipRow("Recent searches", recent, clear));
    }

    if (interests.length || recent.length) show(); else hide();
  }

  // Typing (2+ chars): up to 5 plain-string suggestions.
  function renderSuggestions(items) {
    listbox.textContent = "";
    items = items.filter(function (v) { return typeof v === "string"; }).slice(0, MAX);
    if (!items.length) { hide(); return; }
    items.forEach(function (value) {
      listbox.appendChild(makeButton("search-suggestion", value, function () { choose(value); }, "option"));
    });
    show();
  }

  function fetchSuggestions(query) {
    if (!endpoint) return;
    var seq = ++requestSeq;
    var url = endpoint + (endpoint.indexOf("?") === -1 ? "?" : "&") +
      "q=" + encodeURIComponent(query.slice(0, 40));
    fetch(url, {
      credentials: "same-origin",
      headers: { "X-Requested-With": "XMLHttpRequest" }
    })
      .then(function (response) {
        if (!response.ok) return { suggestions: [] };
        return response.json();
      })
      .then(function (data) {
        if (seq !== requestSeq) return; // a newer query is in flight
        renderSuggestions(Array.isArray(data.suggestions) ? data.suggestions : []);
      })
      .catch(function () { if (seq === requestSeq) hide(); });
  }

  function onInput() {
    if (timer) clearTimeout(timer);
    var value = (input.value || "").trim();
    if (value === "") { renderFocus(); return; }
    if (value.length < 2) { hide(); return; }
    timer = setTimeout(function () { fetchSuggestions(value); }, DEBOUNCE_MS);
  }

  input.addEventListener("focus", function () {
    if ((input.value || "").trim() === "") renderFocus();
    else if ((input.value || "").trim().length >= 2) fetchSuggestions((input.value || "").trim());
  });

  input.addEventListener("input", onInput);
  input.addEventListener("blur", function () { window.setTimeout(hide, 150); });
  input.addEventListener("keydown", function (event) {
    if (event.key === "Escape") hide();
  });

  if (form) {
    form.addEventListener("submit", function () { saveRecent(input.value || ""); });
  }
})();
