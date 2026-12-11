// "Suggest activity ideas": category/title aware, privacy-preserving, safe DOM.
// Only fills fields on click; never submits and never uses innerHTML.
(function () {
  "use strict";

  var box = document.getElementById("activity-suggest");
  if (!box) return;

  var runButton = document.getElementById("suggest-run");
  var results = document.getElementById("suggest-results");
  var endpoint = box.getAttribute("data-endpoint");
  var form = box.closest("form");
  var titleInput = form ? form.querySelector('[name="title"]') : null;
  var categorySelect = form ? form.querySelector('[name="category"]') : null;
  var otherWrap = document.querySelector("[data-other-category]");
  var otherInput = document.getElementById("suggest-other-category");
  var otherError = document.querySelector("[data-other-category-error]");

  var CATEGORY_ICONS = {
    "movies": "i-category-movies",
    "outdoors-adventure": "i-category-outdoors-adventure",
    "food-drinks": "i-category-food-drinks",
    "sports-fitness": "i-category-sports-fitness",
    "games-hangouts": "i-category-games-hangouts",
    "arts-culture": "i-category-arts-culture",
    "music-events": "i-category-music-events",
    "study-learning": "i-category-study-learning",
    "travel-road-trips": "i-category-travel-road-trips",
    "volunteering": "i-category-volunteering",
    "other": "i-category-other"
  };
  var ICON_FALLBACK = "i-activity";
  var BUDGET_LABELS = {
    "budget_low": "Low budget",
    "budget_medium": "Medium budget",
    "budget_high": "High budget"
  };
  var MAX_QUERY = 40;
  var autoFilling = false;

  function csrfToken() {
    var input = box.querySelector('input[name="csrfmiddlewaretoken"]');
    return input ? input.value : "";
  }

  function categoryCards() {
    if (!form) return [];
    return Array.prototype.slice.call(form.querySelectorAll("[data-category-card]"));
  }

  function selectedCategorySlug() {
    var cards = categoryCards();
    for (var i = 0; i < cards.length; i++) {
      if (cards[i].getAttribute("aria-pressed") === "true") {
        return cards[i].getAttribute("data-category-slug") || "";
      }
    }
    return "";
  }

  function setField(name, value) {
    if (!form || value === undefined || value === null || value === "") return;
    var field = form.querySelector('[name="' + name + '"]');
    if (!field) return;
    field.value = String(value);
    field.dispatchEvent(new Event("input", { bubbles: true }));
    field.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function clearResults() {
    results.textContent = "";
    results.removeAttribute("aria-busy");
  }

  // Always textContent; never innerHTML.
  function showNote(text, options) {
    var opts = options || {};
    clearResults();
    var note = document.createElement("p");
    note.className = "suggest-note" + (opts.error ? " is-error" : "");
    note.textContent = text;
    results.appendChild(note);
    if (opts.retry) {
      var retry = document.createElement("button");
      retry.type = "button";
      retry.className = "btn btn-secondary btn-sm suggest-retry";
      retry.textContent = "Try again";
      retry.addEventListener("click", function () {
        requestSuggestions();
      });
      results.appendChild(retry);
    }
  }

  function iconFor(slug) {
    return CATEGORY_ICONS[slug] || ICON_FALLBACK;
  }

  function iconElement(slug) {
    var svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("class", "icon icon-sm suggest-icon");
    svg.setAttribute("aria-hidden", "true");
    var use = document.createElementNS("http://www.w3.org/2000/svg", "use");
    use.setAttribute("href", "#" + iconFor(slug));
    svg.appendChild(use);
    return svg;
  }

  function renderSuggestions(suggestions) {
    clearResults();
    suggestions.forEach(function (suggestion) {
      var item = document.createElement("button");
      item.type = "button"; // never submit
      item.className = "suggest-item";
      item.setAttribute("aria-label", "Use suggestion " + (suggestion.title || ""));

      var main = document.createElement("span");
      main.className = "suggest-item-main";
      main.appendChild(iconElement(suggestion.category_key));
      var title = document.createElement("span");
      title.className = "suggest-title";
      title.textContent = suggestion.title || suggestion.name || "";
      main.appendChild(title);
      item.appendChild(main);

      var meta = document.createElement("span");
      meta.className = "suggest-meta";
      if (typeof suggestion.match === "number") {
        var match = document.createElement("span");
        match.className = "suggest-match";
        match.textContent = suggestion.match + "% match";
        meta.appendChild(match);
      }
      if (suggestion.reason) {
        var reason = document.createElement("span");
        reason.className = "suggest-reason";
        reason.textContent = suggestion.reason; // aggregate only
        meta.appendChild(reason);
      }
      if (suggestion.budget) {
        var budget = document.createElement("span");
        budget.className = "suggest-budget";
        budget.textContent = BUDGET_LABELS[suggestion.budget] || "Budget varies";
        meta.appendChild(budget);
      }
      item.appendChild(meta);

      item.addEventListener("click", function (event) {
        event.preventDefault();
        event.stopPropagation();
        fillForm(suggestion); // does NOT submit
      });
      results.appendChild(item);
    });
  }

  function chooseCategory(slug) {
    if (!slug) return false;
    var cards = categoryCards();
    for (var i = 0; i < cards.length; i++) {
      if (cards[i].getAttribute("data-category-slug") === slug) {
        cards[i].click(); // the steps script syncs the select + card state
        return true;
      }
    }
    return false;
  }

  // Clicking a suggestion fills the title and its category card; group size and
  // area stay exactly as the user typed them.
  function fillForm(suggestion) {
    autoFilling = true;
    try {
      setField("title", suggestion.title || suggestion.name);
      var chosen = chooseCategory(suggestion.category_key);
      if (!chosen) {
        setField("category", suggestion.category_id);
      }
      if (suggestion.budget) {
        setField("budget", suggestion.budget);
      }
    } finally {
      autoFilling = false;
    }
  }

  function hideOtherError() {
    if (!otherError) return;
    otherError.hidden = true;
    otherError.textContent = "";
  }

  function showOtherError(message) {
    if (!otherError) return;
    otherError.textContent = message;
    otherError.hidden = false;
  }

  function syncOtherField() {
    var isOther = selectedCategorySlug() === "other";
    if (otherWrap) {
      otherWrap.classList.toggle("is-open", isOther);
      otherWrap.setAttribute("aria-hidden", isOther ? "false" : "true");
    }
    if (otherInput) otherInput.disabled = !isOther;
    if (!isOther) hideOtherError();
  }

  function onContextChange() {
    syncOtherField();
    if (!autoFilling) clearResults(); // stale suggestions never survive a change
  }

  function currentQuery(slug) {
    if (slug === "other") {
      var word = otherInput ? otherInput.value.replace(/\s+/g, " ").trim() : "";
      if (!word) {
        showOtherError("Type your own category first, e.g. karaoke, board games or pottery.");
        if (otherInput) otherInput.focus();
        return null;
      }
      hideOtherError();
      return word.slice(0, MAX_QUERY);
    }
    return titleInput ? titleInput.value.trim().slice(0, MAX_QUERY) : "";
  }

  function selectedInviteeIds() {
    var select = document.getElementById("suggest-invitees");
    var ids = [];
    if (!select) return ids;
    for (var i = 0; i < select.options.length; i++) {
      if (select.options[i].selected) ids.push(select.options[i].value);
    }
    return ids;
  }

  function currentGroupSize() {
    var suggestion = document.getElementById("suggest-group-size");
    if (suggestion && suggestion.value !== "") return suggestion.value;
    if (!form) return "";
    var min = form.querySelector('[name="min_participants"]');
    if (min && min.value !== "") return min.value;
    var max = form.querySelector('[name="max_participants"]');
    if (max && max.value !== "") return max.value;
    return "";
  }

  function currentArea() {
    var suggestion = document.getElementById("suggest-area");
    if (suggestion && suggestion.value.trim() !== "") return suggestion.value.trim();
    if (!form) return "";
    var location = form.querySelector('[name="location"]');
    return location ? location.value.trim() : "";
  }

  function requestSuggestions() {
    if (!endpoint) {
      showNote("Suggestions aren't available yet. You can still create your activity.",
        { error: true });
      return;
    }

    var slug = selectedCategorySlug();
    var query = currentQuery(slug);
    if (query === null) return; // "Other" needs its word; red hint already shown

    var params = new URLSearchParams();
    selectedInviteeIds().forEach(function (id) { params.append("invitee_ids", id); });
    params.set("group_size", currentGroupSize());
    params.set("area", currentArea());
    params.set("category", slug);
    params.set("query", query);

    if (runButton) runButton.disabled = true;
    showNote("Looking for ideas…");
    results.setAttribute("aria-busy", "true");

    fetch(endpoint, {
      method: "POST",
      headers: { "X-CSRFToken": csrfToken(), "Content-Type": "application/x-www-form-urlencoded" },
      body: params.toString(),
      credentials: "same-origin"
    })
      .then(function (response) {
        return response.json().then(function (data) { return { ok: response.ok, data: data }; })
          .catch(function () { return { ok: false, data: null }; });
      })
      .then(function (result) {
        var data = result.data || {};
        var suggestions = Array.isArray(data.suggestions) ? data.suggestions : [];
        if (result.ok && data.ok && suggestions.length) {
          renderSuggestions(suggestions);
          return;
        }
        var code = data.code || (result.ok ? "empty" : "error");
        if (code === "no_model") {
          showNote("Suggestions aren't available yet. The recommender model is missing.", { error: true, retry: true });
        } else if (code === "rate_limited" || code === "error") {
          showNote(data.note || "Something went wrong. Please try again.", { error: true, retry: true });
        } else if (data.note) {
          showNote(data.note);
        } else {
          showNote("No suggestions yet. Try a different word or category.", { error: true, retry: true });
        }
      })
      .catch(function () {
        // Never break the page.
        showNote("Something went wrong. Please try again.", { error: true, retry: true });
      })
      .then(function () {
        if (runButton) runButton.disabled = false;
        results.removeAttribute("aria-busy");
      });
  }

  if (runButton) {
    runButton.addEventListener("click", function (event) {
      event.preventDefault(); // never submit the surrounding form
      requestSuggestions();
    });
  }

  if (form) {
    form.addEventListener("change", onContextChange);
    form.addEventListener("input", onContextChange);
  }

  categoryCards().forEach(function (card) {
    card.addEventListener("click", function () {
      syncOtherField();
      if (card.getAttribute("data-category-slug") === "other" && otherInput && !autoFilling) {
        otherInput.focus();
      }
    });
  });

  if (otherInput) {
    otherInput.addEventListener("input", function () {
      hideOtherError();
      clearResults();
    });
  }

  syncOtherField();
})();
