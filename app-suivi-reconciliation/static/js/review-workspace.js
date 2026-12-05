/* Local simulations deliberately have no name and never enter a request payload. */
(() => {
  "use strict";
  const workspace = document.getElementById("decision-workspace");
  if (!workspace) return;
  const {units, euros, decimal} = window.ReviewMoney;
  const tabs = [...workspace.querySelectorAll("[data-decision-tab]")];
  const inputs = [...workspace.querySelectorAll("[data-atlas-proposed]")];
  const individual = workspace.querySelector("[data-individual-simulation]");
  const individualForm = workspace.querySelector("[data-review-form]");
  const manualData = document.getElementById("manual-candidates");
  const entries = new Map((manualData ? JSON.parse(manualData.textContent) : []).map(entry => [entry.ref, entry]));
  const buttons = individualForm ? [...individualForm.querySelectorAll("button[type=submit]")] : [];
  let mode = workspace.dataset.defaultMode;
  const changed = input => units(input.value) !== units(input.dataset.current) ||
    units(input.value) === null && input.value.trim() !== "";
  const selectedSage = () => {
    if (!individualForm) return null;
    const selected = [...individualForm.querySelectorAll('[name="manual_refs"]:checked')].map(field => entries.get(field.value));
    if (!selected.length || selected.some(entry => !entry?.identity_complete || units(entry.amount) === null)) return null;
    return selected.reduce((total, entry) => total + units(entry.amount), 0n);
  };
  const sageAmount = () => {
    const selected = selectedSage();
    if (selected !== null) return selected;
    if (!individualForm) return null;
    const action = individualForm.elements.amount_mode?.value;
    const context = document.getElementById("allocation-context");
    return action === "SET" ? units(individualForm.elements.amount.value) : action === "KEEP" && context ? units(JSON.parse(context.textContent).source) : null;
  };
  function update() {
    let simulated = false;
    inputs.forEach(input => {
      const dirty = changed(input), invalid = units(input.value) === null && (dirty || input.value.trim() !== "");
      simulated ||= dirty;
      input.classList.toggle("is-modified", dirty); input.setAttribute("aria-invalid", String(invalid));
      const scope = input.closest("td") || input.closest("[data-individual-simulation]");
      const status = scope?.querySelector("[data-amount-state]");
      if (status) status.textContent = invalid ? "Montant à vérifier" : dirty ? "Simulation non enregistrée" : "";
    });
    workspace.querySelector("[data-simulation-warning]").hidden = !simulated;
    workspace.dataset.simulationPending = String(simulated);
    buttons.forEach(button => { button.disabled = simulated; });
    const group = document.getElementById("group-confirm");
    if (group) group.disabled = simulated || group.dataset.allocationValid !== "true";
    const input = individual?.querySelector("[data-atlas-proposed]");
    if (input) {
      const proposed = units(input.value), sage = sageAmount();
      individual.querySelector("[data-individual-sim-gap]").textContent = `Écart ${changed(input) ? "simulé " : ""}Sage − Atlas : ${euros(proposed !== null && sage !== null ? sage - proposed : null)}`;
      individual.querySelector("[data-align-individual]").disabled = selectedSage() === null;
    }
    const overview = document.querySelector("[data-simulated-overview]");
    if (overview) {
      const dirty = mode === "group" ? overview.dataset.groupModified === "true" : Boolean(input && changed(input));
      overview.hidden = !dirty;
      if (mode === "individual" && input && changed(input)) {
        const proposed = units(input.value), current = units(input.dataset.current);
        const currentTotal = units(workspace.dataset.currentTotal), sage = units(workspace.dataset.sageTotal);
        const total = proposed !== null && current !== null && currentTotal !== null ? currentTotal + proposed - current : null;
        overview.querySelector("[data-simulated-atlas]").textContent = euros(total);
        overview.querySelector("[data-simulated-gap]").textContent = euros(total !== null && sage !== null ? sage - total : null);
      }
    }
  }
  const setMode = next => {
    mode = next;
    window.GroupReview?.closePicker();
    tabs.forEach(tab => {
      const active = tab.dataset.decisionTab === mode;
      tab.setAttribute("aria-selected", String(active)); tab.tabIndex = active ? 0 : -1;
    });
    workspace.querySelectorAll("[data-decision-panel]").forEach(panel => { panel.hidden = panel.dataset.decisionPanel !== mode; });
    if (mode === "group") window.GroupReview?.update();
    update();
  };
  tabs.forEach((tab, index) => {
    tab.addEventListener("click", () => setMode(tab.dataset.decisionTab));
    tab.addEventListener("keydown", event => {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      const next = event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1 : (index + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
      setMode(tabs[next].dataset.decisionTab); tabs[next].focus();
    });
  });
  inputs.forEach(input => input.addEventListener("input", update));
  workspace.querySelectorAll("[data-restore-amount]").forEach(button => button.addEventListener("click", () => {
    const input = button.parentElement.querySelector("[data-atlas-proposed]");
    input.value = input.dataset.current; input.dispatchEvent(new Event("input", {bubbles: true}));
  }));
  individual?.querySelector("[data-align-individual]")?.addEventListener("click", () => {
    const total = selectedSage(), input = individual.querySelector("[data-atlas-proposed]");
    if (total !== null && input) { input.value = decimal(total); input.dispatchEvent(new Event("input", {bubbles: true})); }
  });
  individualForm?.addEventListener("input", update);
  individualForm?.addEventListener("change", update);
  document.addEventListener("review:group-updated", update);
  workspace.addEventListener("submit", event => {
    if (!event.target.matches("#group-review-form, [data-review-form]")) return;
    // Re-evaluate on submit as well as input; never send a local correction.
    update();
    if (inputs.some(changed)) { event.preventDefault(); workspace.querySelector("[data-simulation-warning]").scrollIntoView({block: "nearest"}); }
  }, true);
  // Only enable editing once all simulation guards are installed.
  inputs.forEach(input => { input.disabled = false; });
  setMode(mode);
})();
