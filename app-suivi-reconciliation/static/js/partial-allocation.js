/** Parts en milliardièmes EUR ; le serveur revalide les montants sous verrou. */
document.addEventListener('DOMContentLoaded', () => {
  const units = value => {
    const raw = String(value ?? '').replace(/[\s\u202f\u00a0]/g, '').replace(',', '.');
    if (!/^-?\d+(\.\d{1,9})?$/.test(raw)) return null;
    const [whole, fraction = ''] = raw.replace('-', '').split('.');
    return (BigInt(whole) * 1000000000n + BigInt(fraction.padEnd(9, '0'))) * (raw.startsWith('-') ? -1n : 1n);
  };
  const format = value => {
    const negative = value < 0n;
    const positive = negative ? -value : value;
    // Afficher les sous-centimes s'ils existent, sans les réserver par arrondi.
    const fraction = String(positive % 1000000000n).padStart(9, '0').replace(/0+$/, '').padEnd(2, '0');
    return `${negative ? '-' : ''}${positive / 1000000000n},${fraction} €`;
  };
  for (const form of document.querySelectorAll('[data-partial-selection]')) {
    const atlas = units(form.dataset.atlasAmount);
    const output = form.querySelector('[data-partial-total]');
    function update() {
      let total = 0n, valid = true;
      for (const row of form.querySelectorAll('[data-partial-row]')) {
        const box = row.querySelector('[name=entries]');
        const input = row.querySelector('[data-partial-amount]');
        input.disabled = !box.checked || box.disabled;
        if (input.disabled) { input.setCustomValidity(''); continue; }
        const amount = units(input.value), available = units(input.dataset.available);
        const invalid = amount === null || available === null || amount === 0n ||
          amount * available <= 0n || (amount < 0n ? -amount : amount) > (available < 0n ? -available : available);
        input.setCustomValidity(invalid ? 'Vérifiez le montant et le solde disponible.' : '');
        valid &&= !invalid;
        if (amount !== null) total += amount;
      }
      output.textContent = valid ? `Cumul affecté : ${format(total)} · reste à couvrir : ${atlas === null ? 'inconnu' : format(atlas - total)}` : 'Vérifiez les montants affectés.';
    }
    form.addEventListener('change', update);
    form.addEventListener('input', update);
    update();
  }
});
