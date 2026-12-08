/* Browser assertions run against synthetic, offline Django-rendered pages. */
(() => {
  const workspace = document.getElementById("decision-workspace"), money = window.ReviewMoney;
  let checks = 0;
  const check = (condition, message) => { checks++; if (!condition) throw Error(message); };
  const input = (field, value) => { field.value = value; field.dispatchEvent(new Event("input", {bubbles: true})); };
  const selected = select => [...select.selectedOptions].map(option => option.value);
  const groupForm = document.getElementById("group-review-form"), button = document.getElementById("group-confirm");
  const selects = [...document.querySelectorAll("[data-group-select]")], rows = [...document.querySelectorAll("[data-group-row]")];
  const all = new Map(JSON.parse(document.getElementById("group-candidates")?.textContent || "[]").map(entry => [entry.ref, entry]));
  const original = selects.map(selected);
  const picker = select => document.getElementById(select.closest("[data-sage-picker]").querySelector("[data-picker-trigger]").getAttribute("aria-controls"));
  const choose = (select, ref) => {
    const root = select.closest("[data-sage-picker]"), trigger = root.querySelector("[data-picker-trigger]");
    if (trigger.getAttribute("aria-expanded") !== "true") trigger.click();
    const menu = picker(select), entry = all.get(ref);
    input(menu.querySelector("[data-picker-search]"), `${entry.document} · ${entry.line}/${entry.analytic_line}`);
    const checkbox = [...menu.querySelectorAll("input[type=checkbox]")].find(field => field.value === ref);
    check(Boolean(checkbox), "search reaches the requested Sage entry"); checkbox.click();
    menu.querySelector("[data-picker-close]").click();
  };
  check(money.units("−1 234,56") === -1234560000000n, "signed French decimals");
  check(money.units("0") === 0n && money.units("-") === null, "zero and invalid input");
  check(money.units("0.000000001") === 1n, "exact nine-decimal source arithmetic");
  check(money.euros(money.units("1234.56")).includes("234,56"), "money formatting");
  check([...workspace.querySelectorAll('[data-atlas-proposed]')].every(field => !field.disabled), "simulation editing is enabled only with guards installed");
  check(!document.getElementById("group-search") && !document.querySelector("[data-group-clear]"), "global search and remove buttons removed");
  const individualTab = document.getElementById("tab-individual"), groupTab = document.getElementById("tab-group");
  if (groupForm) {
    check(groupTab.getAttribute("aria-selected") === "true" && document.getElementById("mode-individual").hidden, "group mode default");
    check(selects.every(select => select.hidden), "native multiple selectors are never displayed");
    check(rows.filter(row => !row.hidden).length === Math.min(25, rows.length), "bounded visible rows");
    if (rows.length > 25) {
      document.getElementById("group-next").click();
      check(rows[0].hidden && !rows[25].hidden, "second table page");
      document.getElementById("group-prev").click();
    }
    const fixed = rows.filter(row => row.dataset.fixed === "true");
    check(fixed.every(row => !row.querySelector("[data-atlas-proposed], [data-group-select]")), "validated rows are protected");
    if (document.body.dataset.fixture === "mismatch") {
      const entries = [...all.values()].filter(entry => entry.available);
      selects.forEach((select, i) => choose(select, entries[i].ref));
      check(button.disabled, "global financial balance does not validate mismatched rows");
      document.querySelector("[data-align-group]").click();
      check(button.disabled && workspace.dataset.simulationPending === "true", "aligned simulation stays blocked");
      input(groupForm.elements.group_justification, "Correction documentée");
      check(!button.disabled, "aligned corrections can be confirmed with a justification");
      input(groupForm.elements.group_justification, "   ");
      check(button.disabled, "whitespace is not a justification");
      check([...groupForm.querySelectorAll("[data-group-gap]")].every(node => node.textContent === "0,00 €"), "simulated row gaps become zero");
      check(document.querySelector("[data-total-gap]").textContent === "0,00 €", "compensated corrections keep the global gap at zero");
      document.querySelector("[data-restore-group-amounts]").click();
      check(button.disabled && workspace.dataset.simulationPending === "false", "restored mismatches remain invalid");
      document.getElementById("group-restore").click();
    } else if (selects.length && original[0].length) {
      const select = selects[0], root = select.closest("[data-sage-picker]");
      root.querySelector("[data-picker-trigger]").click();
      check(!picker(select).hidden && picker(select).querySelectorAll("input[type=checkbox]").length <= 40, "bounded dropdown options");
      const unavailable = [...picker(select).querySelectorAll("input[type=checkbox]")].filter(field => !all.get(field.value).available);
      check(unavailable.every(field => field.disabled), "unavailable entries are disabled");
      picker(select).dispatchEvent(new KeyboardEvent("keydown", {key: "Escape", bubbles: true}));
      check(picker(select).hidden, "Escape closes the dropdown");
      choose(select, original[0][0]);
      check(!selected(select).length && button.disabled, "deselection is integrated into the dropdown");
      document.getElementById("group-restore").click();
      check(selected(select)[0] === original[0][0], "restore original assignments");
      if (selects.length > 1 && original[1].length && money.units(all.get(original[0][0]).amount) === money.units(all.get(original[1][0]).amount)) {
        window.confirm = () => true; choose(select, original[1][0]);
        check(selected(select)[0] === original[1][0] && selected(selects[1])[0] === original[0][0], "explicit permutation");
        document.getElementById("group-restore").click();
        window.confirm = () => false; choose(select, original[1][0]);
        check(selected(select).length === 2 && button.disabled, "multiple selection and duplicate protection");
        document.getElementById("group-restore").click();
      }
      const proposed = select.closest("tr").querySelector("[data-atlas-proposed]");
      if (proposed) {
        const current = proposed.value, initialRefs = selected(select).join();
        input(proposed, money.decimal(money.units(current) + 1000000000n));
        check(button.disabled && workspace.dataset.simulationPending === "true", "unpersisted amount blocks confirmation");
        check(!document.querySelector("[data-simulated-overview]").hidden, "global simulated indicators are explicit");
        check(document.querySelector('[data-simulated-atlas]').textContent === money.euros(money.units(workspace.dataset.currentTotal) + 1000000000n), "a non-compensated correction updates the global simulated Atlas amount");
        const values = new FormData(groupForm);
        check(values.get(proposed.name) === proposed.value, "proposed Atlas amount belongs to its group request");
        const event = new Event("submit", {bubbles: true, cancelable: true});
        groupForm.dispatchEvent(event); check(event.defaultPrevented, "submit guard blocks simulated values");
        document.getElementById("group-restore").click();
        check(proposed.value !== current, "resetting assignments preserves amount corrections");
        const comment = document.getElementById("group-comment"); comment.value = "Brouillon de groupe";
        individualTab.click();
        check(document.getElementById("mode-group").hidden && !document.getElementById("mode-individual").hidden, "only one treatment mode is visible");
        groupTab.click();
        check(comment.value === "Brouillon de groupe" && selected(select).join() === initialRefs && proposed.value !== current, "mode switches preserve selections, amounts and comment");
        select.closest("tr").querySelector("[data-restore-amount]").click();
        check(proposed.value === current && workspace.dataset.simulationPending === "false", "restore current amount, including existing corrections");
        input(proposed, "-12,34"); check(proposed.getAttribute("aria-invalid") === "false" && button.disabled, "signed decimal simulation");
        input(proposed, "0"); check(proposed.getAttribute("aria-invalid") === "false", "zero is a valid simulation");
        input(proposed, "-"); check(proposed.getAttribute("aria-invalid") === "true" && button.disabled, "incomplete amounts cannot be confirmed");
        groupForm.querySelector("[data-restore-group-amounts]").click();
        input(proposed, money.decimal(money.units(current) + 1000000000n));
        groupForm.querySelector("[data-align-group]").click();
        check(money.units(proposed.value) === money.units(all.get(selected(select)[0]).amount), "explicit alignment uses the selected Sage amount");
        groupForm.querySelector("[data-restore-group-amounts]").click();
      }
    }
  } else check(!groupTab && !document.getElementById("mode-individual").hidden, "isolated line has only individual treatment");
  individualTab?.click();
  const solo = document.getElementById("individual-atlas-proposed"), form = document.querySelector("[data-review-form]");
  if (solo && form) {
    const current = solo.value, comment = form.querySelector('[name="comment"]'); comment.value = "Brouillon individuel";
    input(solo, money.decimal((money.units(current) || 0n) + 2000000000n));
    check([...form.querySelectorAll("button[type=submit]")].every(button => button.disabled), "individual validation is blocked by a simulation");
    const event = new Event("submit", {bubbles: true, cancelable: true}); form.dispatchEvent(event);
    check(event.defaultPrevented && new FormData(form).get(solo.name) === solo.value, "individual correction is submitted only with a valid decision");
    groupTab?.click(); individualTab?.click();
    check(solo.value !== current && comment.value === "Brouillon individuel", "individual drafts survive mode switches");
    solo.parentElement.querySelector("[data-restore-amount]").click();
    check(workspace.dataset.simulationPending === "false", "individual current amount can be restored");
    const sage = form.querySelector('[name="manual_refs"]');
    if (sage) {
      sage.checked = true; sage.dispatchEvent(new Event("change", {bubbles: true}));
      document.querySelector("[data-align-individual]").click();
      const entry = JSON.parse(document.getElementById("manual-candidates").textContent).find(entry => entry.ref === sage.value);
      check(money.units(solo.value) === money.units(entry.amount), "individual explicit alignment");
      solo.parentElement.querySelector("[data-restore-amount]").click();
    }
  }
  groupTab?.click();
  if (document.getElementById("group-comment")) document.getElementById("group-comment").value = "";
  document.querySelectorAll("[data-atlas-proposed]").forEach(field => { field.value = field.dataset.current; field.dispatchEvent(new Event("input", {bubbles: true})); });
  check(workspace.dataset.simulationPending === "false", "no persistent simulation state");
  return {checks, rows: rows.length, fixture: document.body.dataset.fixture || "medium"};
})();
