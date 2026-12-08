/* Exact display arithmetic, shared by local previews. No request or persistence. */
(() => {
  const scale = 1000000000n;
  const units = value => {
    const raw = String(value ?? "").replace(/[\s\u202f\u00a0]/g, "").replace("−", "-").replace(",", ".");
    if (!/^-?(?:\d+(?:\.\d{0,9})?|\.\d{1,9})$/.test(raw)) return null;
    const [whole, fraction = ""] = raw.replace("-", "").split(".");
    return (BigInt(whole || "0") * scale + BigInt(fraction.padEnd(9, "0"))) * (raw.startsWith("-") ? -1n : 1n);
  };
  const abs = n => n < 0n ? -n : n;
  const decimal = value => `${value < 0n ? "-" : ""}${abs(value) / scale}.${String(abs(value) % scale).padStart(9, "0").replace(/0+$/, "") || "00"}`;
  const euros = value => {
    if (value === null) return "—";
    const positive = abs(value);
    let cents = positive / 10000000n;
    const tail = positive % 10000000n;
    if (tail > 5000000n || tail === 5000000n && cents % 2n) cents++;
    const whole = String(cents / 100n).replace(/\B(?=(\d{3})+(?!\d))/g, "\u202f");
    return `${value < 0n && cents ? "−" : ""}${whole},${String(cents % 100n).padStart(2, "0")} €`;
  };
  window.ReviewMoney = {units, euros, decimal, abs};
})();
