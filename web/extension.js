"use strict";
(function () {
  // The screenshot slot fills itself once web/img/lens.png exists.
  const shot = document.getElementById("shot"), slot = document.getElementById("slot");
  shot.addEventListener("load", () => { shot.hidden = false; slot.hidden = true; });
  if (shot.complete && shot.naturalWidth) { shot.hidden = false; slot.hidden = true; }

  // The zip ships with the extension; until then, say so instead of a broken download.
  fetch("static/redline-lens.zip", { method: "HEAD" }).then((r) => {
    if (r.ok) return;
    const zip = document.getElementById("zip");
    zip.removeAttribute("href"); zip.setAttribute("aria-disabled", "true"); zip.classList.add("ghost");
    zip.style.pointerEvents = "none"; zip.style.opacity = ".6";
    document.getElementById("zip-note").textContent = "The download is coming in the next version.";
  }).catch(() => {});

  // On a hosted demo, name its address.
  fetch("api/coverage").then((r) => r.json()).then((c) => {
    if (c.hosted) document.getElementById("this-site").textContent = location.origin;
  }).catch(() => {});
})();
