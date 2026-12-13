// Plays your own clips (login_video/1.mp4, 2.mp4, ...) behind the sign-in form, one after another,
// then the drawn "offer accepted" scene, then starts over. Muted, so browsers allow it to start
// by itself. Skipped on small screens and when the computer asks for reduced motion.
(function () {
  var video = document.querySelector(".story-video");
  var finale = document.querySelector(".story-finale");
  if (!video || !finale) { return; }
  var clips = (video.dataset.clips || "").split(" ").filter(Boolean);
  var wide = window.matchMedia("(min-width: 820px)").matches;
  var calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (!clips.length || !wide || calm) { video.hidden = true; return; }
  var FINALE_MS = 9000;
  var at = 0;

  function play(index) {
    at = index;
    finale.classList.remove("play");
    video.hidden = false;
    video.src = clips[at];
    var started = video.play();
    if (started && started.catch) { started.catch(function () { /* autoplay refused: stay on the first frame */ }); }
  }
  function next() {
    if (at + 1 < clips.length) { play(at + 1); return; }
    video.hidden = true;            // last clip done: show the drawn ending
    void finale.offsetWidth;        // restart its animation from the beginning
    finale.classList.add("play");
    window.setTimeout(function () { play(0); }, FINALE_MS);
  }
  video.addEventListener("ended", next);
  video.addEventListener("error", next); // a clip that will not play is skipped
  play(0);
})();
