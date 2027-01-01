// liveaux: the few things that need a script. Every page works without it.
(function () {
  "use strict";

  // --- Social: share buttons -------------------------------------------------------------
  // The phone's share sheet where there is one; otherwise the link goes to the clipboard.
  // The button stays hidden without the script, so nothing on the page is broken without it.
  function setUpShare() {
    var canShare = typeof navigator.share === "function";

    function writeText(text) {
      if (navigator.clipboard && navigator.clipboard.writeText) return navigator.clipboard.writeText(text);
      return new Promise(function (resolve, reject) {
        var field = document.createElement("textarea");
        field.value = text;
        field.setAttribute("readonly", "");
        field.style.position = "fixed";
        field.style.opacity = "0";
        document.body.appendChild(field);
        field.select();
        var ok = false;
        try { ok = document.execCommand("copy"); } catch (e) {}
        field.remove();
        (ok ? resolve : reject)();
      });
    }

    document.querySelectorAll("[data-share]").forEach(function (box) {
      var button = box.querySelector("button");
      var status = box.querySelector(".share-status");
      var url = box.dataset.shareUrl || window.location.href;
      var title = box.dataset.shareTitle || document.title;
      var timer;
      box.hidden = false;

      function say(text) {
        status.textContent = text;
        clearTimeout(timer);
        timer = setTimeout(function () { status.textContent = ""; }, 2500);
      }

      function copy() {
        writeText(url).then(
          function () { say("Link copied"); },
          function () { say("Couldn't copy the link"); }
        );
      }

      button.addEventListener("click", function () {
        if (!canShare) return copy();
        navigator.share({ title: title, url: url }).catch(function (error) {
          // Closing the share sheet is not an error; anything else falls back to copying.
          if (error && error.name !== "AbortError") copy();
        });
      });
    });
  }
  // --- end social ---------------------------------------------------------------------------

  // ---- Elsewhere: ratings from other sites --------------------------------------------------
  // The item page shows the scores liveaux has stored. When they're old, the block carries
  // data-elsewhere: fetch that fragment (the server fetches fresh scores) and swap it in.
  // If anything goes wrong the stored scores just stay; the page never breaks over this.
  function loadElsewhere() {
    var block = document.querySelector("[data-elsewhere]");
    if (!block || !window.fetch) return;
    var url = block.getAttribute("data-elsewhere");
    block.classList.add("is-loading");
    var controller = window.AbortController ? new AbortController() : null;
    var timer = setTimeout(function () { if (controller) controller.abort(); }, 20000);

    function quiet() {
      block.classList.remove("is-loading");
      block.removeAttribute("data-elsewhere");
      var looking = block.querySelector(".elsewhere-looking");
      if (looking) looking.textContent = "Couldn't reach the other sites just now";
    }

    fetch(url, {
      credentials: "same-origin",
      headers: { "X-Requested-With": "fetch" },
      signal: controller ? controller.signal : undefined
    })
      .then(function (response) {
        if (!response.ok) throw new Error(response.status);
        return response.text();
      })
      .then(function (html) {
        clearTimeout(timer);
        var holder = document.createElement("div");
        holder.innerHTML = html;
        var fresh = holder.querySelector(".elsewhere");
        if (!fresh) return quiet();
        fresh.removeAttribute("data-elsewhere");  // one fetch per page load is enough
        fresh.classList.add("is-fresh");
        block.replaceWith(fresh);
      })
      .catch(function () {
        clearTimeout(timer);
        quiet();
      });
  }
  // ---- end Elsewhere -----------------------------------------------------------------------

  // ---- Menus: keep the focused link in sight across a sideways-scrolling row ----------------
  function keepFocusInView() {
    document.addEventListener("focusin", function (event) {
      var link = event.target && event.target.closest ? event.target.closest("a") : null;
      if (!link) return;
      var track = link.closest(".side-nav-track, .filters");
      if (!track || track.scrollWidth <= track.clientWidth) return;
      var box = track.getBoundingClientRect();
      var rect = link.getBoundingClientRect();
      if (rect.left < box.left) track.scrollLeft += rect.left - box.left - 8;
      else if (rect.right > box.right) track.scrollLeft += rect.right - box.right + 8;
    });
  }
  // ---- end menus ---------------------------------------------------------------------------

  function ready() {
    setUpShare();
    loadElsewhere();
    keepFocusInView();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", ready);
  } else {
    ready();
  }
})();
