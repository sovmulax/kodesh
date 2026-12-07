// Envoi des fichiers d'un dépôt avec une barre de progression.
// Sans JavaScript, le formulaire s'envoie normalement : ce script ne fait qu'ajouter la barre.
(function () {
  "use strict";

  function megabytes(bytes) {
    return (bytes / 1000000).toLocaleString("fr-FR", { maximumFractionDigits: 1 }) + " Mo";
  }

  document.addEventListener("DOMContentLoaded", function () {
    var form = document.querySelector("form[data-upload-progress]");
    var overlay = document.querySelector(".upload-overlay");
    var input = form && form.querySelector("input[type=file]");
    var summary = form && form.querySelector("[data-file-summary]");
    if (input && summary) {
      input.addEventListener("change", function () {
        var total = 0;
        for (var i = 0; i < input.files.length; i++) total += input.files[i].size;
        summary.textContent = input.files.length
          ? input.files.length + " fichier" + (input.files.length > 1 ? "s" : "") + " · " + megabytes(total)
          : "";
      });
    }
    if (!form || !overlay || !window.FormData || !window.XMLHttpRequest) return;
    var bar = overlay.querySelector(".progress");
    var fill = bar.querySelector("span");
    var status = overlay.querySelector("[data-upload-status]");

    form.addEventListener("submit", function (event) {
      if (!form.checkValidity()) return;
      event.preventDefault();
      var xhr = new XMLHttpRequest();
      xhr.open("POST", form.action || window.location.href);

      xhr.upload.addEventListener("progress", function (e) {
        if (!e.lengthComputable) return;
        var percent = Math.round((e.loaded / e.total) * 100);
        fill.style.width = percent + "%";
        bar.setAttribute("aria-valuenow", String(percent));
        status.textContent = percent < 100
          ? percent + " % · " + megabytes(e.loaded) + " sur " + megabytes(e.total)
          : "Fichiers reçus, enregistrement sur le serveur…";
      });

      xhr.addEventListener("load", function () {
        // Dépôt accepté : le serveur redirige vers la page du dépôt (écran d'attente).
        if (xhr.status === 200 && xhr.responseURL && xhr.responseURL !== window.location.href) {
          window.location.assign(xhr.responseURL);
          return;
        }
        // Formulaire refusé : on affiche la page renvoyée, avec ses messages d'erreur.
        document.open();
        document.write(xhr.responseText);
        document.close();
      });

      xhr.addEventListener("error", function () {
        overlay.hidden = true;
        alert("L'envoi a échoué (connexion interrompue ?). Vérifiez votre réseau et recommencez.");
      });

      overlay.hidden = false;
      xhr.send(new FormData(form));
    });
  });
})();
