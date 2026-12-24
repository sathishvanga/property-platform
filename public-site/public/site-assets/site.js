/* Small comforts only. Every page works with this file missing.
   Served from the same origin, no inline script, no event-handler attributes
   (the site's content security policy allows nothing else). */
(function () {
  "use strict";

  document.documentElement.classList.add("js");

  // Sort: apply as soon as a choice is made (the Sort button is hidden when this runs).
  document.querySelectorAll("[data-autosubmit]").forEach(function (el) {
    el.addEventListener("change", function () {
      if (el.form) el.form.submit();
    });
  });

  // The photo viewer and the phone filter sheet are opened by plain #links and :target.
  // Here: keep Back from stepping through every photo, add keys, and move focus in.
  function go(hash) {
    if (hash) window.location.replace(hash);
  }

  function openPanel() {
    return document.querySelector(".viewer:target, .filters:target");
  }

  document.addEventListener("click", function (event) {
    var link = event.target.closest ? event.target.closest('.viewer a[href^="#"]') : null;
    if (!link) return;
    event.preventDefault();
    go(link.getAttribute("href"));
  });

  document.addEventListener("keydown", function (event) {
    var panel = openPanel();
    if (!panel) return;
    var target = null;
    if (event.key === "Escape") target = panel.querySelector("[data-close], .filters__close");
    if (panel.classList.contains("viewer")) {
      if (event.key === "ArrowRight") target = panel.querySelector("[data-next][href]");
      if (event.key === "ArrowLeft") target = panel.querySelector("[data-prev][href]");
    }
    if (target && target.getAttribute("href")) {
      event.preventDefault();
      go(target.getAttribute("href"));
    }
  });

  function focusPanel() {
    var panel = openPanel();
    if (!panel) return;
    var first = panel.querySelector("[data-focus]");
    if (first) first.focus({ preventScroll: true });
  }

  window.addEventListener("hashchange", focusPanel);
  // On arrival at an address with a #panel: the browser goes to the panel itself while the page
  // loads, which takes focus away again, so wait until it has.
  window.addEventListener("load", function () {
    setTimeout(focusPanel, 0);
  });

  // Close the small-screen menu when a click lands outside it.
  document.addEventListener("click", function (event) {
    document.querySelectorAll("details.menu[open]").forEach(function (menu) {
      if (!menu.contains(event.target)) menu.removeAttribute("open");
    });
  });
})();
