/* Local draft only. The server rechecks identities, amounts and availability. */
(() => {
  "use strict";
  const form = document.getElementById("group-review-form");
  if (!form) return;
  const read = id => JSON.parse(document.getElementById(id).textContent);
  const entries = new Map(read("group-entries").map(entry => [entry.ref, entry]));
  const initial = read("group-initial");
  // Sage source amounts have at most nine decimals. Never sum binary floats.
  const amount = value => {
    if (!/^-?\d+(\.\d{1,9})?$/.test(String(value))) return null;
    const [whole, fraction = ""] = String(value).replace("-", "").split(".");
    return (BigInt(whole) * 1000000000n + BigInt(fraction.padEnd(9, "0"))) * (String(value).startsWith("-") ? -1n : 1n);
  };
  const abs = n => n < 0n ? -n : n;
  const euros = n => {
    const cents = (abs(n) + 5000000n) / 10000000n;
    return `${n < 0n ? "−" : ""}${cents / 100n},${String(cents % 100n).padStart(2, "0")} €`;
  };
  const tolerance = amount(read("group-tolerance"));
  const selects = [...form.querySelectorAll("[data-group-select]")];
  const refs = select => [...select.selectedOptions].map(option => option.value);
  const label = entry => `${entry.document} · ${entry.line}/${entry.analytic_line} · ${entry.amount} € · ${entry.date} · ${entry.third_party} · ${entry.label}`;
  const setRefs = (select, values) => {
    values.forEach(ref => {
      if (![...select.options].some(option => option.value === ref) && entries.has(ref)) {
        select.add(new Option(label(entries.get(ref)), ref));
      }
    });
    [...select.options].forEach(option => { option.selected = values.includes(option.value); });
  };
  const populate = select => {
    const selected = refs(select), search = document.getElementById("group-search").value.toLocaleLowerCase();
    select.replaceChildren();
    // Bound the native option list even for hundreds of entries. Selected entries
    // stay visible while the shared search narrows the available candidates.
    const choices = [...entries.values()].filter(entry => label(entry).toLocaleLowerCase().includes(search)).slice(0, 100);
    new Set([...selected, ...choices.map(entry => entry.ref)]).forEach(ref => {
      select.add(new Option(label(entries.get(ref)), ref, false, selected.includes(ref)));
    });
  };
  let previous = new Map(selects.map(select => [select, refs(select)]));
  const validFor = (select, values) => {
    const target = amount(select.closest("tr").dataset.amount);
    const numbers = values.map(ref => amount(entries.get(ref)?.amount));
    if (target === null || !numbers.length || numbers.includes(null)) return false;
    const total = numbers.reduce((a, b) => a + b, 0n);
    return abs(total - target) <= tolerance && total * target >= 0n;
  };
  const update = () => {
    const owners = new Map();
    selects.forEach(select => refs(select).forEach(ref => owners.set(ref, (owners.get(ref) || 0) + 1)));
    let total = 0n, valid = true;
    selects.forEach(select => {
      const row = select.closest("tr"), chosen = refs(select);
      const numbers = chosen.map(ref => amount(entries.get(ref)?.amount));
      const value = numbers.includes(null) ? null : numbers.reduce((a, b) => a + b, 0n);
      const target = amount(row.dataset.amount);
      const duplicate = chosen.some(ref => owners.get(ref) > 1);
      const error = duplicate ? "Écriture attribuée plusieurs fois : modifiez la répartition." :
        !chosen.length ? "Choisissez une écriture." : !validFor(select, chosen) ? "Écart hors tolérance." : "";
      row.querySelector("[data-group-error]").textContent = error;
      row.querySelector("[data-group-total]").textContent = value === null ? "—" : euros(value);
      row.querySelector("[data-group-gap]").textContent = value === null || target === null ? "—" : euros(value - target);
      select.setAttribute("aria-invalid", String(Boolean(error)));
      if (error) valid = false;
      if (value !== null) total += value;
    });
    document.getElementById("group-summary").textContent = `Cette opération permettra de valider ${selects.length} rapprochement(s) pour ${euros(total)}. ${valid ? "La répartition est complète." : "Complétez ou corrigez les affectations."}`;
    document.getElementById("group-confirm").disabled = !valid;
    previous = new Map(selects.map(select => [select, refs(select)]));
  };
  selects.forEach(select => select.addEventListener("focus", () => populate(select)));
  selects.forEach(select => select.addEventListener("change", () => {
    const chosen = refs(select), old = previous.get(select);
    if (chosen.length === 1 && old.length === 1 && chosen[0] !== old[0]) {
      const peer = selects.find(other => other !== select && refs(other).includes(chosen[0]));
      if (peer && refs(peer).length === 1 && validFor(select, chosen) && validFor(peer, old) &&
          window.confirm(`Permuter explicitement les écritures des lignes ${select.closest("tr").cells[0].textContent.trim()} et ${peer.closest("tr").cells[0].textContent.trim()} ?`)) {
        setRefs(peer, old);
      }
    }
    update();
  }));
  document.getElementById("group-restore").addEventListener("click", () => {
    selects.forEach(select => setRefs(select, initial[select.name.replace("group_refs_", "")] || []));
    update();
  });
  form.querySelectorAll("[data-group-clear]").forEach(button => button.addEventListener("click", () => {
    setRefs(button.closest("tr").querySelector("select"), []);
    update();
  }));
  document.getElementById("group-search").addEventListener("input", () => {
    selects.filter(select => !select.closest("tr").hidden).forEach(populate);
  });
  const rows = [...form.querySelectorAll("[data-group-row]")];
  let page = 0;
  const showPage = () => {
    rows.forEach((row, i) => { row.hidden = i < page * 25 || i >= (page + 1) * 25; });
    document.getElementById("group-page-status").textContent = `Page ${page + 1} / ${Math.ceil(rows.length / 25)}`;
    document.getElementById("group-prev").disabled = page === 0;
    document.getElementById("group-next").disabled = (page + 1) * 25 >= rows.length;
  };
  if (rows.length > 25) {
    document.getElementById("group-page-controls").hidden = false;
    document.getElementById("group-prev").addEventListener("click", () => { page--; showPage(); });
    document.getElementById("group-next").addEventListener("click", () => { page++; showPage(); });
    showPage();
  }
  form.addEventListener("submit", () => {
    document.getElementById("group-confirm").disabled = true;
    document.getElementById("group-summary").textContent = "Validation en cours…";
  });
  update();
})();
