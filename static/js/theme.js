// Thème clair ou sombre et couleur principale : boutons de la barre latérale ; couleurs du thème
// pour les dessins (canvas).
//
// Le choix est rangé sous la clé « theme » (auto, light ou dark), la même que l'admin de Django :
// changer de thème d'un côté le change aussi de l'autre. Le <head> de base.html l'applique avant
// l'affichage (data-theme sur <html>), pour éviter un éclair du mauvais thème.
(function () {
  "use strict";

  var root = document.documentElement;
  var ORDER = ["auto", "light", "dark"];
  var LABELS = { auto: "Thème : comme l'ordinateur", light: "Thème : clair", dark: "Thème : sombre" };

  // Les couleurs de tokens.css s'écrivent light-dark(clair, sombre), parfois tirées de la couleur
  // principale (color-mix) : on les résout sur un élément témoin, puis on les ramène en
  // « rgb(r, g, b) » en les peignant sur un pixel, pour les passer à un canvas.
  var probe = null, pixel = null;
  window.kodeshColor = function (name, fallback) {
    if (!probe) {
      probe = document.createElement("span");
      probe.hidden = true;
      document.body.appendChild(probe);
      pixel = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
    }
    probe.style.color = "";
    probe.style.color = "var(" + name + ")";
    var value = getComputedStyle(probe).color;
    if (!value) return fallback;
    pixel.clearRect(0, 0, 1, 1);
    pixel.fillStyle = fallback || "#000";
    pixel.fillStyle = value;
    pixel.fillRect(0, 0, 1, 1);
    var d = pixel.getImageData(0, 0, 1, 1).data;
    return "rgb(" + d[0] + ", " + d[1] + ", " + d[2] + ")";
  };

  // Couleur principale : rangée sous « kodesh-primary » ; vide = l'orange d'origine.
  var PRIMARY_KEY = "kodesh-primary", DEFAULT_PRIMARY = "#ff9a00";

  function textOn(hex) {
    var n = parseInt(hex.slice(1), 16);
    var l = [n >> 16, (n >> 8) & 255, n & 255].map(function (c) {
      c /= 255;
      return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * l[0] + 0.7152 * l[1] + 0.0722 * l[2] > 0.18 ? "#141414" : "#ffffff";
  }

  function primary() {
    var value = "";
    try { value = localStorage.getItem(PRIMARY_KEY) || ""; } catch (e) { /* navigation privée */ }
    return /^#[0-9a-f]{6}$/i.test(value) ? value.toLowerCase() : "";
  }

  function setPrimary(value) {
    value = /^#[0-9a-f]{6}$/i.test(value || "") ? value.toLowerCase() : "";
    if (value === DEFAULT_PRIMARY) value = "";
    if (value) {
      root.style.setProperty("--k-primary", value);
      root.style.setProperty("--k-on-primary", textOn(value));
    } else {
      root.style.removeProperty("--k-primary");
      root.style.removeProperty("--k-on-primary");
    }
    try {
      if (value) localStorage.setItem(PRIMARY_KEY, value); else localStorage.removeItem(PRIMARY_KEY);
    } catch (e) { /* navigation privée */ }
    announce();
  }

  function showPrimary() {
    var value = primary() || DEFAULT_PRIMARY;
    document.querySelectorAll("[data-primary]").forEach(function (swatch) {
      if (swatch.classList.contains("swatch")) swatch.setAttribute("aria-pressed", String(swatch.dataset.primary === value));
    });
    document.querySelectorAll("[data-primary-input]").forEach(function (input) { input.value = value; });
  }

  function current() {
    var value = root.dataset.theme;
    return ORDER.indexOf(value) >= 0 ? value : "auto";
  }

  function announce() {
    document.querySelectorAll("[data-theme-toggle]").forEach(function (button) {
      var theme = current();
      button.dataset.current = theme;
      button.title = LABELS[theme] + " (cliquer pour changer)";
      button.setAttribute("aria-label", LABELS[theme]);
    });
    showPrimary();
    document.dispatchEvent(new CustomEvent("kodesh:theme"));
  }

  function set(theme) {
    root.dataset.theme = theme;
    try { localStorage.setItem("theme", theme); } catch (e) { /* navigation privée */ }
    announce();
  }

  document.addEventListener("click", function (event) {
    var button = event.target.closest("[data-theme-toggle]");
    if (button) set(ORDER[(ORDER.indexOf(current()) + 1) % ORDER.length]);
    var swatch = event.target.closest("[data-primary]");
    if (swatch) setPrimary(swatch.dataset.primary);
    // Un clic ailleurs referme le choix de couleur.
    document.querySelectorAll("details.appearance[open]").forEach(function (details) {
      if (!details.contains(event.target)) details.open = false;
    });
  });
  document.addEventListener("input", function (event) {
    if (event.target.matches("[data-primary-input]")) setPrimary(event.target.value);
  });
  document.addEventListener("keydown", function (event) {
    if (event.key !== "Escape") return;
    document.querySelectorAll("details.appearance[open]").forEach(function (details) { details.open = false; });
  });
  if (window.matchMedia) {
    var media = window.matchMedia("(prefers-color-scheme: dark)");
    var changed = function () { if (current() === "auto") announce(); };
    if (media.addEventListener) media.addEventListener("change", changed);
  }
  announce();
})();
