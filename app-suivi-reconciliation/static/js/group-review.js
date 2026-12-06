/* Local assignment editor. Submission keeps the existing group_refs_* contract. */
(() => {
  "use strict";
  const form = document.getElementById("group-review-form");
  if (!form) return;
  const {units, euros, decimal, abs} = window.ReviewMoney;
  const read = id => JSON.parse(document.getElementById(id).textContent);
  const candidates = new Map(read("group-candidates").map(entry => [entry.ref, entry]));
  const initial = read("group-initial"), tolerance = units(read("group-tolerance"));
  const selects = [...form.querySelectorAll("[data-group-select]")];
  const rows = [...form.querySelectorAll("[data-group-row]")];
  const refs = select => [...select.selectedOptions].map(option => option.value);
  const label = entry => `${entry.document} · ${entry.line}/${entry.analytic_line}`;
  const setRefs = (select, values) => {
    values.forEach(ref => {
      if (![...select.options].some(option => option.value === ref) && candidates.has(ref))
        select.add(new Option(label(candidates.get(ref)), ref));
    });
    [...select.options].forEach(option => { option.selected = values.includes(option.value); });
  };
  const owners = () => {
    const result = new Map();
    selects.forEach(select => refs(select).forEach(ref => {
      if (!result.has(ref)) result.set(ref, []);
      result.get(ref).push(select);
    }));
    return result;
  };
  const sum = select => {
    const chosen = refs(select), amounts = chosen.map(ref => units(candidates.get(ref)?.amount));
    return !chosen.length || amounts.includes(null) ? null : amounts.reduce((a, b) => a + b, 0n);
  };
  const compatible = (select, chosen) => {
    const target = units(select.closest("tr").querySelector("[data-atlas-proposed]")?.value ?? select.closest("tr").dataset.amount);
    const amounts = chosen.map(ref => units(candidates.get(ref)?.amount));
    if (target === null || !amounts.length || amounts.includes(null)) return false;
    const total = amounts.reduce((a, b) => a + b, 0n);
    return abs(total - target) <= tolerance && total * target >= 0n;
  };
  const usable = select => {
    const occupied = owners(), chosen = refs(select);
    return chosen.length > 0 && chosen.every(ref => candidates.get(ref)?.available &&
      candidates.get(ref)?.identity_complete && units(candidates.get(ref)?.amount) !== null && occupied.get(ref).length === 1);
  };
  let active = null;
  const closePicker = (focus = false) => {
    if (!active) return;
    active.menu.hidden = true;
    active.trigger.setAttribute("aria-expanded", "false");
    if (focus) active.trigger.focus();
    active = null;
  };
  const position = () => {
    if (!active) return;
    const rect = active.trigger.getBoundingClientRect(), menu = active.menu;
    const viewport = document.documentElement.clientWidth;
    const width = Math.min(540, viewport - 24);
    menu.style.width = `${width}px`;
    menu.style.left = `${Math.max(12, Math.min(rect.left, viewport - width - 12))}px`;
    const below = innerHeight - rect.bottom - 12, above = rect.top - 12;
    const useBelow = below >= 260 || below >= above;
    const height = Math.min(440, Math.max(130, useBelow ? below : above));
    menu.style.maxHeight = `${height}px`;
    menu.style.top = `${useBelow ? Math.max(12, rect.bottom + 5) : Math.max(12, rect.top - Math.min(menu.scrollHeight, height) - 5)}px`;
  };
  const renderOptions = picker => {
    const occupied = owners(), selected = refs(picker.select);
    const query = picker.search.value.toLocaleLowerCase();
    const choices = [...candidates.values()].filter(entry =>
      `${label(entry)} ${entry.third_party} ${entry.label} ${entry.amount}`.toLocaleLowerCase().includes(query));
    const pages = Math.max(1, Math.ceil(choices.length / 40));
    picker.page = Math.min(picker.page, pages - 1);
    picker.options.replaceChildren();
    choices.slice(picker.page * 40, (picker.page + 1) * 40).forEach(entry => {
      const option = document.createElement("label"); option.className = "sage-option";
      option.classList.toggle("is-unavailable", !entry.available);
      const check = document.createElement("input"); check.type = "checkbox";
      check.value = entry.ref; check.checked = selected.includes(entry.ref); check.disabled = !entry.available;
      const content = document.createElement("span"), title = document.createElement("strong"), detail = document.createElement("small");
      title.textContent = label(entry);
      const assigned = occupied.get(entry.ref) || [];
      const status = !entry.available ? "Indisponible · déjà réservée" : assigned.length ?
        `Attribuée à ${assigned.map(select => select.closest("tr").cells[0].textContent.trim()).join(", ")}` : "Disponible";
      detail.textContent = `${entry.date} · ${entry.third_party || "Tiers non renseigné"} · ${entry.label || "Sans libellé"} · ${status}`;
      content.append(title, detail);
      const money = document.createElement("span"); money.className = "entry-amount"; money.textContent = euros(units(entry.amount));
      option.append(check, content, money); picker.options.append(option);
      check.addEventListener("change", () => {
        const old = refs(picker.select);
        const chosen = check.checked ? [...old, entry.ref] : old.filter(ref => ref !== entry.ref);
        const peer = (occupied.get(entry.ref) || []).find(select => select !== picker.select);
        if (check.checked && peer && old.length === 1 && refs(peer).length === 1 &&
            compatible(picker.select, [entry.ref]) && compatible(peer, old) &&
            window.confirm(`Permuter les écritures des lignes ${picker.select.closest("tr").cells[0].textContent.trim()} et ${peer.closest("tr").cells[0].textContent.trim()} ?`)) {
          setRefs(picker.select, [entry.ref]); setRefs(peer, old);
        } else setRefs(picker.select, chosen);
        picker.select.dispatchEvent(new Event("change", {bubbles: true}));
        renderOptions(picker);
        // Keep keyboard focus on the same entry after its state refresh.
        [...picker.options.querySelectorAll("input")].find(input => input.value === entry.ref)?.focus();
      });
    });
    if (!choices.length) { const empty = document.createElement("p"); empty.textContent = "Aucune écriture correspondante."; picker.options.append(empty); }
    picker.pagination.replaceChildren();
    if (pages > 1) {
      const previous = document.createElement("button"), next = document.createElement("button"), status = document.createElement("span");
      previous.type = next.type = "button"; previous.className = next.className = "button ghost compact";
      previous.textContent = "Précédent"; next.textContent = "Suivant"; status.textContent = `${picker.page + 1} / ${pages}`;
      previous.disabled = picker.page === 0; next.disabled = picker.page === pages - 1;
      previous.onclick = () => { picker.page--; renderOptions(picker); };
      next.onclick = () => { picker.page++; renderOptions(picker); };
      picker.pagination.append(previous, status, next);
    }
    position();
  };
  selects.forEach(select => {
    const root = select.closest("[data-sage-picker]");
    const picker = {select, root, trigger: root.querySelector("[data-picker-trigger]"),
      menu: root.querySelector(".sage-picker-menu"), search: root.querySelector("[data-picker-search]"),
      options: root.querySelector("[data-picker-options]"), pagination: root.querySelector("[data-picker-pagination]"), page: 0};
    document.body.append(picker.menu);
    picker.trigger.addEventListener("click", () => {
      if (active === picker) { closePicker(); return; }
      closePicker(); active = picker; picker.menu.hidden = false;
      picker.trigger.setAttribute("aria-expanded", "true"); renderOptions(picker); position(); picker.search.focus();
    });
    picker.trigger.addEventListener("keydown", event => {
      if (event.key === "ArrowDown") { event.preventDefault(); picker.trigger.click(); }
    });
    picker.search.addEventListener("input", () => { picker.page = 0; renderOptions(picker); });
    picker.menu.querySelector("[data-picker-close]").addEventListener("click", () => closePicker(true));
    select.addEventListener("change", update);
  });
  document.addEventListener("pointerdown", event => {
    if (active && !active.menu.contains(event.target) && !active.trigger.contains(event.target)) closePicker();
  });
  document.addEventListener("keydown", event => { if (event.key === "Escape" && active) { event.preventDefault(); closePicker(true); } });
  document.addEventListener("focusin", event => {
    if (active && !active.menu.contains(event.target) && !active.trigger.contains(event.target)) closePicker();
  });
  window.addEventListener("resize", position);
  document.addEventListener("scroll", event => { if (active && !active.menu.contains(event.target)) position(); }, true);

  function update() {
    const occupied = owners(); let valid = true, displayValid = true, proposedTotal = 0n, sageTotal = 0n, complete = true, modified = false;
    rows.forEach(row => {
      const select = row.querySelector("[data-group-select]"), input = row.querySelector("[data-atlas-proposed]");
      const current = units(row.dataset.amount), proposed = input ? units(input.value) : current;
      const value = select ? sum(select) : units(row.dataset.allocated);
      const chosen = select ? refs(select) : [];
      const duplicate = chosen.some(ref => (occupied.get(ref) || []).length > 1);
      const coherent = proposed !== null && value !== null && abs(value - proposed) <= tolerance && value * proposed >= 0n;
      const exactCorrection = current === proposed || proposed !== null && proposed % 10000000n === 0n && value === proposed;
      const error = !select ? "" : duplicate ? "Écriture attribuée plusieurs fois." : !chosen.length ? "Choisissez une écriture." : !usable(select) ? "Écriture indisponible ou incomplète." : !coherent ? "Écart hors tolérance." : !exactCorrection ? "La correction Atlas au centime doit égaler exactement le Sage affecté." : "";
      row.classList.toggle("row-incoherent", Boolean(error));
      row.querySelector("[data-group-total]").textContent = euros(value);
      row.querySelector("[data-group-gap]").textContent = euros(value !== null && proposed !== null ? value - proposed : null);
      if (select) {
        row.querySelector("[data-group-error]").textContent = error;
        row.querySelector("[data-picker-label]").textContent = chosen.length ? chosen.map(ref => {
          const entry = candidates.get(ref); return entry ? `${label(entry)} · ${euros(units(entry.amount))}` : "Écriture disparue";
        }).join(" + ") : "Choisir les écritures Sage";
        if (!usable(select) || !coherent || !exactCorrection) valid = false;
      }
      if (error || !coherent) displayValid = false;
      if (current !== proposed) modified = true;
      if (proposed === null || value === null) complete = false;
      proposedTotal += proposed ?? 0n; sageTotal += value ?? 0n;
    });
    form.querySelector("[data-proposed-total]").textContent = euros(complete ? proposedTotal : null);
    form.querySelector("[data-sage-total]").textContent = euros(complete ? sageTotal : null);
    form.querySelector("[data-total-gap]").textContent = euros(complete ? sageTotal - proposedTotal : null);
    form.querySelector("[data-total-simulation]").hidden = !modified;
    const badge = document.getElementById("group-validity");
    badge.textContent = modified ? "Corrections proposées" : displayValid ? "Affectations cohérentes" : "Affectations à compléter";
    badge.className = `badge ${modified || !displayValid ? "warning" : "success"}`;
    const newTotal = selects.reduce((total, select) => total + (sum(select) ?? 0n), 0n);
    document.getElementById("group-summary").textContent = `${selects.length} rapprochement(s) pour ${euros(newTotal)}.${modified ? " Corrections à confirmer." : !valid ? " Vérifiez les affectations individuelles." : " Prêt à confirmer."}`;
    const button = document.getElementById("group-confirm"); button.dataset.allocationValid = String(valid); button.disabled = !valid;
    const overview = document.querySelector("[data-simulated-overview]");
    overview.dataset.groupModified = String(modified);
    overview.querySelector("[data-simulated-atlas]").textContent = euros(complete ? proposedTotal : null);
    overview.querySelector("[data-simulated-gap]").textContent = euros(complete ? sageTotal - proposedTotal : null);
    document.dispatchEvent(new Event("review:group-updated"));
  }
  form.addEventListener("input", event => { if (event.target.matches("[data-atlas-proposed]")) update(); });
  form.querySelector("[data-align-group]").addEventListener("click", () => {
    selects.forEach(select => {
      const input = select.closest("tr").querySelector("[data-atlas-proposed]");
      if (input && usable(select)) input.value = decimal(sum(select));
    }); update();
  });
  form.querySelector("[data-restore-group-amounts]").addEventListener("click", () => {
    form.querySelectorAll("[data-atlas-proposed]").forEach(input => { input.value = input.dataset.current; }); update();
  });
  document.getElementById("group-restore").addEventListener("click", () => {
    selects.forEach(select => setRefs(select, initial[select.name.replace("group_refs_", "")] || []));
    closePicker(); update();
  });
  let page = 0;
  const showPage = () => {
    closePicker(); rows.forEach((row, i) => { row.hidden = i < page * 25 || i >= (page + 1) * 25; });
    document.getElementById("group-page-status").textContent = `Page ${page + 1} / ${Math.ceil(rows.length / 25)}`;
    document.getElementById("group-prev").disabled = page === 0;
    document.getElementById("group-next").disabled = (page + 1) * 25 >= rows.length;
  };
  if (rows.length > 25) {
    document.getElementById("group-page-controls").hidden = false;
    document.getElementById("group-prev").addEventListener("click", () => { page--; showPage(); });
    document.getElementById("group-next").addEventListener("click", () => { page++; showPage(); }); showPage();
  }
  form.addEventListener("submit", event => {
    if (document.getElementById("group-confirm").disabled) { event.preventDefault(); return; }
    document.getElementById("group-confirm").disabled = true;
    document.getElementById("group-summary").textContent = "Validation en cours…";
  });
  window.GroupReview = {update, closePicker}; update();
})();
