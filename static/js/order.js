// Écran d'ordre des audios (page vidéo) : formes d'onde, glisser-déposer, flèches, écoute.
(function () {
  "use strict";

  // Couleurs du thème (clair ou sombre) : voir theme.js.
  function color(name, fallback) {
    return window.kodeshColor ? window.kodeshColor(name, fallback) : fallback;
  }

  // Forme d'onde : une barre par pic, en miroir autour de l'axe.
  function draw(canvas) {
    var peaks = (canvas.dataset.peaks || "").split(",").map(Number).filter(function (n) { return !isNaN(n); });
    var ratio = window.devicePixelRatio || 1;
    var width = canvas.clientWidth, height = canvas.clientHeight;
    if (!width || !height || !peaks.length) return;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    var ctx = canvas.getContext("2d");
    ctx.scale(ratio, ratio);
    ctx.clearRect(0, 0, width, height);
    var out = canvas.closest(".order-out");
    ctx.fillStyle = out ? color("--k-border", "#d6d3cc") : color("--k-accent", "#2f5d8a");
    var bars = Math.min(peaks.length, Math.floor(width / 2));
    var step = peaks.length / bars, middle = height / 2;
    for (var i = 0; i < bars; i++) {
      var peak = 0;
      for (var j = Math.floor(i * step); j < Math.floor((i + 1) * step); j++) peak = Math.max(peak, peaks[j] || 0);
      var bar = Math.max(1, peak * (height - 2));
      ctx.fillRect(i * (width / bars), middle - bar / 2, Math.max(1, width / bars - 0.5), bar);
    }
  }

  function drawAll() {
    document.querySelectorAll("canvas.wave").forEach(draw);
  }

  function renumber(list) {
    list.querySelectorAll(".order-item").forEach(function (item, index) {
      var rank = item.querySelector(".order-rank");
      if (rank) rank.textContent = index + 1;
    });
  }

  function markChanged(form) {
    form.classList.add("order-changed");
  }

  function setup() {
    var list = document.getElementById("order-list");
    var form = document.getElementById("order-form");
    drawAll();
    window.addEventListener("resize", drawAll);
    document.addEventListener("kodesh:theme", drawAll);
    if (!list || !form) return;

    // Clic sur la forme d'onde : écouter à cet endroit.
    list.addEventListener("click", function (event) {
      var canvas = event.target.closest("canvas.wave");
      if (!canvas) return;
      var audio = canvas.closest(".order-item").querySelector("audio");
      var fraction = (event.clientX - canvas.getBoundingClientRect().left) / canvas.clientWidth;
      var seek = function () {
        if (isFinite(audio.duration)) audio.currentTime = fraction * audio.duration;
        audio.play();
      };
      if (audio.readyState >= 1) seek(); else { audio.addEventListener("loadedmetadata", seek, { once: true }); audio.load(); }
    });

    // Flèches : monter ou descendre d'un cran.
    list.addEventListener("click", function (event) {
      var button = event.target.closest("[data-move]");
      if (!button) return;
      var item = button.closest(".order-item");
      if (button.dataset.move === "-1" && item.previousElementSibling) {
        list.insertBefore(item, item.previousElementSibling);
      } else if (button.dataset.move === "1" && item.nextElementSibling) {
        list.insertBefore(item.nextElementSibling, item);
      } else {
        return;
      }
      renumber(list);
      markChanged(form);
      button.focus();
    });

    // Case « dans la vidéo » : griser tout de suite le fichier retiré.
    list.addEventListener("change", function (event) {
      if (!event.target.matches('input[name="included"]')) return;
      var item = event.target.closest(".order-item");
      item.classList.toggle("order-out", !event.target.checked);
      var canvas = item.querySelector("canvas.wave");
      if (canvas) draw(canvas);
      markChanged(form);
    });

    // Glisser-déposer.
    var dragged = null;
    list.addEventListener("dragstart", function (event) {
      dragged = event.target.closest(".order-item");
      if (!dragged) return;
      dragged.classList.add("order-dragging");
      event.dataTransfer.effectAllowed = "move";
      event.dataTransfer.setData("text/plain", dragged.dataset.id);
    });
    list.addEventListener("dragover", function (event) {
      if (!dragged) return;
      event.preventDefault();
      var target = event.target.closest(".order-item");
      if (!target || target === dragged) return;
      var box = target.getBoundingClientRect();
      var after = event.clientY > box.top + box.height / 2;
      list.insertBefore(dragged, after ? target.nextElementSibling : target);
    });
    list.addEventListener("drop", function (event) {
      if (dragged) event.preventDefault();
    });
    list.addEventListener("dragend", function () {
      if (!dragged) return;
      dragged.classList.remove("order-dragging");
      dragged = null;
      renumber(list);
      markChanged(form);
    });

    // Prévenir avant de quitter la page avec un ordre non enregistré.
    form.addEventListener("submit", function () { form.classList.remove("order-changed"); });
    window.addEventListener("beforeunload", function (event) {
      if (form.classList.contains("order-changed")) event.preventDefault();
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", setup);
  else setup();
})();
