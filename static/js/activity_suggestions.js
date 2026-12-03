// "Suggest activity ideas": privacy-preserving, safe rendering, never submits.
(function () {
  "use strict";

  var box = document.getElementById("activity-suggest");
  if (!box) return;

  var runButton = document.getElementById("suggest-run");
  var results = document.getElementById("suggest-results");
  var endpoint = box.getAttribute("data-endpoint");
  var form = document.querySelector("form.form-card");

  function csrfToken() {
    var input = box.querySelector('input[name="csrfmiddlewaretoken"]');
    return input ? input.value : "";
  }

  // Always textContent; never innerHTML.
  function showNote(text) {
    results.textContent = "";
    var note = document.createElement("p");
    note.className = "suggest-note";
    note.textContent = text;
    results.appendChild(note);
  }

  function clearResults() {
    results.textContent = "";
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

  function setField(name, value) {
    if (!form || value === undefined || value === null || value === "") return;
    var field = form.querySelector('[name="' + name + '"]');
    if (!field) return;
    field.value = String(value);
    field.dispatchEvent(new Event("change", { bubbles: true }));
  }

  // Clicking a suggestion only FILLS fields; it must not submit the form.
  function fillForm(suggestion) {
    setField("title", suggestion.title || suggestion.name);
    if (suggestion.category_id !== null && suggestion.category_id !== undefined) {
      setField("category", suggestion.category_id);
    } else if (suggestion.category_key) {
      setField("category", suggestion.category_key);
    }
    setField("budget", suggestion.budget);
  }

  function renderSuggestions(suggestions) {
    clearResults();
    suggestions.forEach(function (suggestion) {
      var item = document.createElement("button");
      item.type = "button"; // never submit
      item.className = "suggest-item";

      var title = document.createElement("span");
      title.className = "suggest-title";
      title.textContent = suggestion.title || suggestion.name || "";
      item.appendChild(title);

      if (suggestion.reason) {
        var reason = document.createElement("span");
        reason.className = "suggest-reason";
        reason.textContent = suggestion.reason; // aggregate only
        item.appendChild(reason);
      }

      if (suggestion.budget) {
        var budget = document.createElement("span");
        budget.className = "suggest-budget";
        budget.textContent = suggestion.budget;
        item.appendChild(budget);
      }

      item.addEventListener("click", function (event) {
        event.preventDefault();
        event.stopPropagation();
        fillForm(suggestion); // does NOT submit
      });
      results.appendChild(item);
    });
  }

  function requestSuggestions() {
    if (!endpoint) { showNote("Suggestions aren't available right now."); return; }
    var params = new URLSearchParams();
    selectedInviteeIds().forEach(function (id) { params.append("invitee_ids", id); });
    params.set("group_size", currentGroupSize());
    params.set("area", currentArea());

    runButton.disabled = true;
    clearResults();
    showNote("Loading suggestions…");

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
        clearResults();
        var data = result.data || {};
        var suggestions = data.suggestions || [];
        if (data.ok && suggestions.length) {
          renderSuggestions(suggestions);
        } else {
          showNote(data.note || "Suggestions aren't available right now. You can still create your activity.");
        }
      })
      .catch(function () {
        // Never break the page.
        showNote("Suggestions aren't available right now. You can still create your activity.");
      })
      .then(function () { runButton.disabled = false; });
  }

  runButton.addEventListener("click", function (event) {
    event.preventDefault(); // never submit the surrounding form
    requestSuggestions();
  });
})();
