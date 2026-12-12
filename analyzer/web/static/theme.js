// Runs in <head>, before the page is drawn, so a saved Light or Dark choice applies with no flash.
// "auto" (nothing saved) follows the computer's own light/dark setting.
(function () {
  var choice = null;
  try { choice = localStorage.getItem("theme"); } catch (e) { /* storage blocked: stay on auto */ }
  if (choice === "light" || choice === "dark") {
    document.documentElement.setAttribute("data-theme", choice);
  }
})();
