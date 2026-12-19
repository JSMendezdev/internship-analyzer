// Forms that call the API can take a while. Show that something is happening and
// stop a second click from sending the request twice.
document.querySelectorAll("form[data-busy]").forEach(function (form) {
  form.addEventListener("submit", function () {
    var button = form.querySelector("button[type=submit]");
    if (!button) return;
    button.textContent = form.dataset.busy;
    button.setAttribute("aria-busy", "true");
    // Disable after this event finishes, or the browser would cancel the submit.
    setTimeout(function () { button.disabled = true; }, 0);
  });
});

// Theme switch: Auto follows the computer's setting; Light and Dark are remembered in this browser.
(function () {
  var root = document.documentElement;
  var buttons = document.querySelectorAll("[data-theme-choice]");
  function show(choice) {
    buttons.forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.dataset.themeChoice === choice));
    });
  }
  show(root.getAttribute("data-theme") || "auto");
  buttons.forEach(function (button) {
    button.addEventListener("click", function () {
      var choice = button.dataset.themeChoice;
      if (choice === "auto") {
        root.removeAttribute("data-theme");
      } else {
        root.setAttribute("data-theme", choice);
      }
      try {
        if (choice === "auto") { localStorage.removeItem("theme"); } else { localStorage.setItem("theme", choice); }
      } catch (e) { /* storage blocked: the choice lasts for this page only */ }
      show(choice);
    });
  });
})();

// Copy buttons: put the text shown next to the button on the clipboard.
document.querySelectorAll("button[data-copy]").forEach(function (button) {
  var label = button.textContent;
  function say(text) {
    button.textContent = text;
    setTimeout(function () { button.textContent = label; }, 2000);
  }
  // Older way, for browsers that refuse the clipboard: select the text and ask to copy it.
  // If even that is refused, the text stays selected so Cmd+C finishes the job.
  function selectAndCopy(source) {
    var range = document.createRange();
    range.selectNodeContents(source);
    var selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
    var done = false;
    try { done = document.execCommand("copy"); } catch (e) { done = false; }
    say(done ? "Copied" : "Selected: press Cmd+C");
  }
  button.addEventListener("click", function () {
    var source = button.closest(".copy-row").querySelector(".paste");
    if (!source) return;
    if (!navigator.clipboard) { selectAndCopy(source); return; }
    navigator.clipboard.writeText(source.textContent).then(
      function () { say("Copied"); },
      function () { selectAndCopy(source); }
    );
  });
});
