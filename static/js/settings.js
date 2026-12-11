/* Settings tabs + two-step dialog. Server-rendered sections remain available without JS. */
(function () {
  "use strict";

  var root = document.querySelector("[data-settings-page]");
  if (!root) return;

  var tabs = Array.prototype.slice.call(root.querySelectorAll("[data-settings-tab]"));
  var panels = Array.prototype.slice.call(root.querySelectorAll("[data-settings-panel]"));
  var names = tabs.map(function (tab) { return tab.getAttribute("data-settings-tab"); });

  function setActive(name, updateLocation) {
    if (names.indexOf(name) === -1) name = names[0] || "security";
    tabs.forEach(function (tab) {
      var selected = tab.getAttribute("data-settings-tab") === name;
      tab.classList.toggle("is-active", selected);
      tab.setAttribute("aria-selected", selected ? "true" : "false");
      tab.tabIndex = selected ? 0 : -1;
    });
    panels.forEach(function (panel) {
      panel.hidden = panel.getAttribute("data-settings-panel") !== name;
    });
    root.setAttribute("data-active-tab", name);
    if (updateLocation && window.history && window.history.replaceState) {
      window.history.replaceState(null, "", "#settings-" + name);
    }
  }

  tabs.forEach(function (tab, index) {
    tab.addEventListener("click", function (event) {
      event.preventDefault();
      setActive(tab.getAttribute("data-settings-tab"), true);
    });
    tab.addEventListener("keydown", function (event) {
      var next = null;
      if (event.key === "ArrowRight") next = (index + 1) % tabs.length;
      if (event.key === "ArrowLeft") next = (index - 1 + tabs.length) % tabs.length;
      if (event.key === "Home") next = 0;
      if (event.key === "End") next = tabs.length - 1;
      if (next === null) return;
      event.preventDefault();
      var name = tabs[next].getAttribute("data-settings-tab");
      setActive(name, true);
      tabs[next].focus();
    });
  });

  var initial = root.getAttribute("data-active-tab") || "security";
  var hashName = window.location.hash.replace(/^#settings-/, "");
  if (names.indexOf(hashName) !== -1) initial = hashName;
  setActive(initial, false);

  var dialog = document.getElementById("twofa-dialog");
  var opener = root.querySelector("[data-twofa-toggle]");
  if (!dialog) return;

  function openDialog() {
    if (typeof dialog.showModal === "function") dialog.showModal();
    else dialog.setAttribute("open", "");
    var currentPassword = dialog.querySelector("[name='current_password']");
    if (currentPassword) currentPassword.focus();
  }

  function closeDialog() {
    if (typeof dialog.close === "function" && dialog.open) dialog.close();
    else dialog.removeAttribute("open");
  }

  // The server renders <dialog open> for no-JS; enhance it as a modal instead.
  if (dialog.open) dialog.close();
  dialog.removeAttribute("open");
  if (opener) opener.addEventListener("click", openDialog);
  Array.prototype.slice.call(dialog.querySelectorAll("[data-dialog-close]")).forEach(function (button) {
    button.addEventListener("click", closeDialog);
  });
  if (root.getAttribute("data-twofa-dialog-open") === "true") openDialog();

  var testDialog = document.getElementById("test-dialog");
  var testCodeDialog = document.getElementById("test-code-dialog");
  var testOpener = root.querySelector("[data-twofa-test]");
  var testCodeDialogWasOpen = Boolean(testCodeDialog && testCodeDialog.open);

  function openTestDialog() {
    if (!testDialog) return;
    if (typeof testDialog.showModal === "function") testDialog.showModal();
    else testDialog.setAttribute("open", "");
    var currentPassword = testDialog.querySelector("#id_current_password_test");
    if (currentPassword) currentPassword.focus();
  }

  function closeTestDialog() {
    if (!testDialog) return;
    if (typeof testDialog.close === "function" && testDialog.open) testDialog.close();
    else testDialog.removeAttribute("open");
  }

  function openTestCodeDialog() {
    if (!testCodeDialog) return;
    if (typeof testCodeDialog.showModal === "function") testCodeDialog.showModal();
    else testCodeDialog.setAttribute("open", "");
    var code = testCodeDialog.querySelector("[name='code']");
    if (code) code.focus();
  }

  function closeTestCodeDialog() {
    if (!testCodeDialog) return;
    if (typeof testCodeDialog.close === "function" && testCodeDialog.open) testCodeDialog.close();
    else testCodeDialog.removeAttribute("open");
  }

  if (testDialog) {
    if (testDialog.open) testDialog.close();
    testDialog.removeAttribute("open");
    if (testOpener) testOpener.addEventListener("click", openTestDialog);
    Array.prototype.slice.call(testDialog.querySelectorAll("[data-test-dialog-close]")).forEach(function (button) {
      button.addEventListener("click", closeTestDialog);
    });
  }
  if (testCodeDialog) {
    if (testCodeDialog.open) testCodeDialog.close();
    testCodeDialog.removeAttribute("open");
    Array.prototype.slice.call(testCodeDialog.querySelectorAll("[data-test-code-dialog-close]")).forEach(function (button) {
      button.addEventListener("click", closeTestCodeDialog);
    });
  }
  if (root.getAttribute("data-twofa-test-dialog-open") === "true") {
    if (testCodeDialogWasOpen) openTestCodeDialog();
    else openTestDialog();
  }
})();
