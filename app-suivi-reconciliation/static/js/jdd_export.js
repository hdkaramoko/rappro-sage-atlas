"use strict";
document.querySelectorAll("[data-jdd-selection]").forEach((form) => {
  const mode = form.querySelector("[name=mode]");
  const filters = form.querySelectorAll("select[multiple]");
  function update() {
    filters.forEach((select) => {
      select.disabled = mode.value === "portfolio";
      if (select.disabled) [...select.options].forEach((option) => { option.selected = false; });
    });
  }
  mode.addEventListener("change", update);
  update();
});
// Le POST natif garde le téléchargement accessible sans JavaScript.
document.querySelectorAll("[data-jdd-download]").forEach((form) => {
  form.addEventListener("submit", async (event) => {
    if (!window.fetch) return;
    event.preventDefault();
    const status = form.querySelector("[data-jdd-status]");
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    status.textContent = "Génération en cours. Le téléchargement commencera après vérification du fichier.";
    try {
      const response = await fetch(form.action, {method: "POST", body: new FormData(form), credentials: "same-origin"});
      if (!response.ok || !response.headers.get("Content-Type")?.includes("spreadsheetml")) {
        const document = new DOMParser().parseFromString(await response.text(), "text/html");
        throw new Error(document.querySelector("[role=alert]")?.textContent || "L’export est indisponible. Rechargez la page pour vérifier votre session et votre sélection.");
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      const name = response.headers.get("Content-Disposition")?.match(/filename="?([^";]+)"?/);
      link.href = url;
      link.download = name ? name[1] : "JDD_corrige.xlsx";
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      status.textContent = "Le fichier est prêt. Le téléchargement a été lancé.";
    } catch (error) {
      status.textContent = error.message || "La génération a échoué. Réessayez.";
    } finally {
      button.disabled = false;
    }
  });
});
