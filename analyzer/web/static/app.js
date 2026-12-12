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
