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

  // The link on this page that opened the viewer. Closing then goes back to before it was
  // opened, so the browser's own Back leaves the page at the next press.
  var opener = null;

  function closeViewer(link) {
    if (!opener) return go(link.getAttribute("href"));
    var back = opener;
    opener = null;
    window.addEventListener("hashchange", function () {
      back.focus({ preventScroll: true });
    }, { once: true });
    window.history.back();
  }

  function openPanel() {
    return document.querySelector(".viewer:target, .filters:target");
  }

  document.addEventListener("click", function (event) {
    if (!event.target.closest) return;
    var photo = event.target.closest('a[href^="#photo-"]');
    if (photo && !photo.closest(".viewer")) opener = photo;
    var link = event.target.closest('.viewer a[href^="#"]');
    if (!link) return;
    event.preventDefault();
    if (link.hasAttribute("data-close")) closeViewer(link);
    else go(link.getAttribute("href"));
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
      if (target.hasAttribute("data-close")) closeViewer(target);
      else go(target.getAttribute("href"));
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

  // A photo that cannot be loaded gives way to the same plain box a home without photos has.
  function photoFailed(img) {
    var box = img.closest(".photo, .viewer__stage");
    if (!box) return;
    var words = document.createElement("span");
    words.textContent = "Photo not available";
    img.remove();
    box.classList.add("photo--none");
    box.appendChild(words);
  }

  document.querySelectorAll("img").forEach(function (img) {
    if (img.complete && img.currentSrc && !img.naturalWidth) photoFailed(img);
    else img.addEventListener("error", function () { photoFailed(img); });
  });

  // Escape closes the small-screen menu and returns to its button.
  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") return;
    document.querySelectorAll("details.menu[open]").forEach(function (menu) {
      menu.removeAttribute("open");
      menu.querySelector("summary").focus();
    });
  });

  // Close the small-screen menu when a click lands outside it.
  document.addEventListener("click", function (event) {
    document.querySelectorAll("details.menu[open]").forEach(function (menu) {
      if (!menu.contains(event.target)) menu.removeAttribute("open");
    });
  });
})();
