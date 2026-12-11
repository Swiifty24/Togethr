/* Create/Edit Activity in four progressive steps. The full form remains usable without JS. */
(function () {
  "use strict";

  var form = document.querySelector("form[data-activity-steps]");
  if (!form) return;

  var steps = Array.prototype.slice.call(form.querySelectorAll("[data-step]"));
  if (!steps.length) return;

  var total = steps.length;
  var current = parseInt(form.getAttribute("data-start-step"), 10) - 1;
  if (isNaN(current) || current < 0 || current > total - 1) current = 0;

  var countEl = form.querySelector("[data-step-count]");
  var progressEl = form.querySelector("[data-step-progress]");
  var progressBar = form.querySelector("[data-step-bar]");
  var names = Array.prototype.slice.call(form.querySelectorAll("[data-step-name]"));
  var errorBox = form.querySelector("[data-step-errors]");
  var summaryBody = form.querySelector("[data-summary-body]");
  var previewBody = form.querySelector("[data-preview-body]");
  var categorySelect = form.querySelector('[name="category"]');
  var categoryCards = Array.prototype.slice.call(form.querySelectorAll("[data-category-card]"));
  var groupSelect = form.querySelector('[name="group_size"]');
  var groupPills = form.querySelector("[data-group-size-pills]");
  var pillButtons = Array.prototype.slice.call(form.querySelectorAll("[data-group-size-value]"));
  var inviteeSelect = form.querySelector("#suggest-invitees");
  var inviteeSearch = form.querySelector("[data-invitee-search]");
  var inviteeCount = form.querySelector("[data-invitee-count]");
  var inviteeOptions = Array.prototype.slice.call(inviteeSelect ? inviteeSelect.options : []);
  var coverInput = form.querySelector('[name="cover_image"]');
  var removeCover = form.querySelector('[name="remove_cover"]');
  var submitButton = form.querySelector("[data-step-submit]");
  var previewObjectUrl = "";

  // Per-category icons keyed by Category.slug. Unknown/new Category rows get i-activity.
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
  var CATEGORY_ICON_FALLBACK = "i-activity";

  function field(name) { return form.querySelector('[name="' + name + '"]'); }

  function value(name) {
    var el = field(name);
    return el && el.value != null ? String(el.value).trim() : "";
  }

  function selectedOption(name) {
    var el = field(name);
    if (!el || el.selectedIndex < 0) return null;
    return el.options[el.selectedIndex] || null;
  }

  function selectedText(name) {
    var option = selectedOption(name);
    if (!option || !option.value) return "";
    return (option.textContent || "").trim();
  }

  function checkedValue(name) {
    var checked = form.querySelector('[name="' + name + '"]:checked');
    return checked ? checked.value : "";
  }

  function checkedLabel(name) {
    var checked = form.querySelector('[name="' + name + '"]:checked');
    if (!checked) return "";
    var label = checked.id ? document.querySelector('label[for="' + checked.id + '"]') : null;
    return label ? (label.textContent || "").trim() : checked.value;
  }

  function makeElement(tag, className, text) {
    var el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function appendRow(list, label, content) {
    var term = makeElement("dt", "", label);
    var detail = makeElement("dd", "", content || "—");
    list.appendChild(term);
    list.appendChild(detail);
  }

  function fieldsIn(container) {
    var fields = Array.prototype.slice.call(container.querySelectorAll("input, select, textarea"));
    return fields.filter(function (el) {
      if (el.disabled || el.type === "hidden") return false;
      if (el.hasAttribute("data-step-ignore")) return false;
      if (el.name === "csrfmiddlewaretoken") return false;
      if (el.id && el.id.indexOf("suggest-") === 0) return false;
      if (el.name && el.name.indexOf("suggest_") === 0) return false;
      return true;
    });
  }

  function invalidFieldsIn(container) {
    return fieldsIn(container).filter(function (el) {
      return el.willValidate && !el.checkValidity();
    });
  }

  function fieldLabel(el) {
    var label = el.id ? document.querySelector('label[for="' + el.id + '"]') : null;
    if (label) return (label.textContent || "").replace(/\s*\*\s*$/, "").trim();
    return el.name || "This field";
  }

  function announce(message) {
    if (errorBox) errorBox.textContent = message || "";
  }

  function fieldErrorMessage(el) {
    var message = el.validationMessage || "Please check this field.";
    return fieldLabel(el) + ": " + message;
  }

  function invalidMessage(fields) {
    return fields.slice(0, 3).map(fieldErrorMessage).join(" ");
  }

  function markInvalid(el) { el.setAttribute("aria-invalid", "true"); }
  function markValid(el) { el.removeAttribute("aria-invalid"); }

  function clearStepErrors(step) {
    fieldsIn(step).forEach(markValid);
  }

  function validateStep(step) {
    clearStepErrors(step);
    var invalid = invalidFieldsIn(step);
    invalid.forEach(markInvalid);
    if (invalid.length) {
      announce(invalidMessage(invalid));
      invalid[0].focus();
      return false;
    }
    announce("");
    return true;
  }

  function releasePreviewObjectUrl() {
    if (previewObjectUrl && window.URL && URL.revokeObjectURL) URL.revokeObjectURL(previewObjectUrl);
    previewObjectUrl = "";
  }

  function coverUrl() {
    var hasFile = coverInput && coverInput.files && coverInput.files.length;
    if (hasFile && window.URL && URL.createObjectURL) {
      releasePreviewObjectUrl();
      previewObjectUrl = URL.createObjectURL(coverInput.files[0]);
      return previewObjectUrl;
    }
    if (previewObjectUrl) releasePreviewObjectUrl();
    if (removeCover && removeCover.checked) return "";
    return form.getAttribute("data-current-cover") || "";
  }

  function coverName() {
    var hasFile = coverInput && coverInput.files && coverInput.files.length;
    if (hasFile) return coverInput.files[0].name;
    if (removeCover && removeCover.checked) return "";
    var currentName = form.getAttribute("data-current-cover-name") || "";
    if (currentName) return currentName;
    if (form.getAttribute("data-current-cover")) return "Current image";
    return "";
  }

  function scheduleText() {
    var date = value("date");
    var start = value("start_time");
    var end = value("end_time");
    var time = start ? (end ? start + "–" + end : start) : end;
    return [date, time].filter(Boolean).join(" · ");
  }

  function selectedInviteeCount() {
    if (!inviteeSelect) return 0;
    var count = 0;
    for (var i = 0; i < inviteeSelect.options.length; i++) {
      if (inviteeSelect.options[i].selected) count++;
    }
    return count;
  }

  function renderInviteeCount() {
    if (!inviteeCount) return;
    var count = selectedInviteeCount();
    inviteeCount.textContent = String(count) + (count === 1 ? " friend invited" : " friends invited");
  }

  function filterInvitees() {
    var query = inviteeSearch ? (inviteeSearch.value || "").trim().toLowerCase() : "";
    inviteeOptions.forEach(function (option) {
      var text = (option.textContent || "").toLowerCase();
      option.hidden = Boolean(query) && text.indexOf(query) === -1;
    });
  }

  function summaryData() {
    var max = value("max_participants");
    var schedule = scheduleText();
    return {
      title: value("title"),
      category: selectedText("category"),
      date: value("date"),
      startTime: value("start_time"),
      endTime: value("end_time"),
      schedule: schedule,
      location: value("location"),
      minParticipants: value("min_participants"),
      maxParticipants: max,
      groupSize: selectedText("group_size"),
      groupSizeKey: value("group_size"),
      budget: selectedText("budget"),
      invitees: selectedInviteeCount(),
      description: value("description"),
      cover: coverName(),
      coverUrl: coverUrl(),
      visibility: checkedValue("visibility"),
      visibilityLabel: checkedLabel("visibility")
    };
  }

  function renderSummary(data) {
    if (!summaryBody) return;
    summaryBody.textContent = "";
    appendRow(summaryBody, "Title", data.title);
    appendRow(summaryBody, "Category", data.category);
    appendRow(summaryBody, "Date", data.date);
    appendRow(summaryBody, "Time", data.startTime ? (data.endTime ? data.startTime + "–" + data.endTime : data.startTime) : "");
    appendRow(summaryBody, "Location", data.location);
    appendRow(summaryBody, "Minimum participants", data.minParticipants);
    appendRow(summaryBody, "Maximum participants", data.maxParticipants || "No limit");
    appendRow(summaryBody, "Expected group size", data.groupSize);
    appendRow(summaryBody, "Budget", data.budget);
    appendRow(summaryBody, "Invitees", data.invitees ? String(data.invitees) + " selected" : "");
    appendRow(summaryBody, "Description", data.description);
    appendRow(summaryBody, "Cover image", data.cover);
    appendRow(summaryBody, "Visibility", data.visibilityLabel || data.visibility);
  }

  function renderPreview(data) {
    if (!previewBody) return;
    previewBody.textContent = "";

    var cover = makeElement("div", "preview-cover");
    if (data.coverUrl) {
      var img = document.createElement("img");
      img.src = data.coverUrl;
      img.alt = "";
      img.loading = "lazy";
      cover.appendChild(img);
    } else {
      cover.appendChild(makeElement("div", "preview-placeholder", "No cover image"));
    }
    previewBody.appendChild(cover);

    var body = makeElement("div", "preview-content");
    if (data.category) body.appendChild(makeElement("span", "pill", data.category));
    body.appendChild(makeElement("h3", "preview-title", data.title || "Your activity"));
    if (data.schedule) body.appendChild(makeElement("p", "preview-meta", data.schedule));
    if (data.location) body.appendChild(makeElement("p", "preview-meta", data.location));
    if (data.description) body.appendChild(makeElement("p", "preview-desc", data.description));
    var people = [];
    if (data.minParticipants) people.push("Minimum " + data.minParticipants);
    if (data.maxParticipants) people.push("maximum " + data.maxParticipants);
    if (data.groupSize) people.push(data.groupSize);
    if (people.length) body.appendChild(makeElement("p", "preview-people", people.join(" · ")));
    previewBody.appendChild(body);
  }

  function syncCategoryCards() {
    var selected = categorySelect ? categorySelect.value : "";
    categoryCards.forEach(function (card) {
      var isSelected = card.getAttribute("data-category-id") === selected;
      card.classList.toggle("is-selected", isSelected);
      card.setAttribute("aria-pressed", isSelected ? "true" : "false");
      var iconName = CATEGORY_ICONS[card.getAttribute("data-category-slug") || ""] || CATEGORY_ICON_FALLBACK;
      var use = card.querySelector("use");
      if (use) use.setAttribute("href", "#" + iconName);
    });
  }

  function syncGroupPills() {
    var selected = groupSelect ? groupSelect.value : "";
    pillButtons.forEach(function (pill) {
      var isSelected = pill.getAttribute("data-group-size-value") === selected;
      pill.classList.toggle("is-selected", isSelected);
      pill.setAttribute("aria-pressed", isSelected ? "true" : "false");
    });
  }

  function update() {
    syncCategoryCards();
    syncGroupPills();
    renderInviteeCount();
    var data = summaryData();
    renderSummary(data);
    renderPreview(data);
  }

  function focusFirstField(step) {
    var fields = fieldsIn(step);
    if (!fields.length) return;
    for (var i = 0; i < fields.length; i++) {
      if (!fields[i].disabled && fields[i].type !== "hidden") {
        fields[i].focus();
        return;
      }
    }
  }

  function focusFirstError(step) {
    var fields = fieldsIn(step);
    var marked = fields.filter(function (el) {
      return el.getAttribute("aria-invalid") === "true" || el.closest(".has-error");
    });
    if (marked.length) { marked[0].focus(); return; }
    var invalid = invalidFieldsIn(step);
    if (invalid.length) { invalid[0].focus(); return; }
    focusFirstField(step);
  }

  function showStep(next, focus) {
    current = Math.max(0, Math.min(total - 1, next));
    steps.forEach(function (step, i) {
      step.hidden = i !== current;
      var back = step.querySelector("[data-step-back]");
      var nextButton = step.querySelector("[data-step-next]");
      if (back) back.hidden = i === 0;
      if (nextButton) nextButton.hidden = i === total - 1;
    });
    if (submitButton) submitButton.hidden = current !== total - 1;
    if (countEl) countEl.textContent = "Step " + (current + 1) + " of " + total;
    if (progressEl) progressEl.setAttribute("aria-valuenow", String(current + 1));
    if (progressBar) progressBar.style.width = String(Math.round(((current + 1) / total) * 100)) + "%";
    names.forEach(function (name, i) {
      name.classList.toggle("is-active", i === current);
      name.classList.toggle("is-done", i < current);
      if (i === current) name.setAttribute("aria-current", "step");
      else name.removeAttribute("aria-current");
    });
    form.setAttribute("data-current-step", String(current + 1));
    if (focus) focusFirstField(steps[current]);
    update();
  }

  function goNext() {
    if (current >= total - 1) return;
    if (!validateStep(steps[current])) return;
    showStep(current + 1, true);
  }

  function goBack() {
    if (current > 0) showStep(current - 1, true);
  }

  categoryCards.forEach(function (card) {
    card.addEventListener("click", function () {
      if (!categorySelect) return;
      categorySelect.value = card.getAttribute("data-category-id") || "";
      categorySelect.dispatchEvent(new Event("change", { bubbles: true }));
    });
  });

  pillButtons.forEach(function (pill) {
    pill.addEventListener("click", function () {
      if (!groupSelect) return;
      groupSelect.value = pill.getAttribute("data-group-size-value") || "";
      groupSelect.dispatchEvent(new Event("change", { bubbles: true }));
    });
  });

  form.addEventListener("click", function (event) {
    var target = event.target;
    var button = target instanceof Element ? target.closest("[data-step-next], [data-step-back]") : null;
    if (!button) return;
    if (button.hasAttribute("data-step-back")) goBack();
    else goNext();
  });

  if (inviteeSearch) inviteeSearch.addEventListener("input", filterInvitees);

  form.addEventListener("input", function (event) {
    var target = event.target;
    if (target && target.checkValidity && target.checkValidity()) markValid(target);
    update();
  });
  form.addEventListener("change", update);

  // Enter advances on earlier steps; on the last step it submits normally.
  form.addEventListener("keydown", function (event) {
    if (event.key !== "Enter") return;
    var tag = event.target && event.target.tagName;
    if (tag === "BUTTON" || tag === "TEXTAREA") return;
    if (current >= total - 1) return;
    event.preventDefault();
    goNext();
  });

  form.addEventListener("submit", function (event) {
    var invalid = invalidFieldsIn(form);
    invalid.forEach(markInvalid);
    if (!invalid.length) return;
    event.preventDefault();
    var panel = invalid[0].closest("[data-step]");
    var stepIndex = panel ? steps.indexOf(panel) : 0;
    showStep(stepIndex >= 0 ? stepIndex : 0, false);
    invalid[0].focus();
    announce(invalidMessage(invalid));
  });

  // JavaScript is active: progressive panels replace the no-JS full-page layout.
  form.classList.add("steps-ready");
  if (groupPills) groupPills.hidden = false;
  if (submitButton) submitButton.hidden = true;
  form.noValidate = true;
  showStep(current, false);

  if (form.querySelector(".has-error, .alert-error")) {
    announce("Please check the highlighted fields on this step.");
    focusFirstError(current);
  }
})();
