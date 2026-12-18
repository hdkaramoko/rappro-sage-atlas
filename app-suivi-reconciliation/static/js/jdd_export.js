"use strict";
(() => {
  const app = document.querySelector("[data-export-app]");
  if (!app) return;
  const text = JSON.parse(document.getElementById("export-ui-text").textContent);
  const $ = (name) => app.querySelector(`[data-${name}]`);
  const form = $("export-form"), generate = $("export-generate");
  const number = new Intl.NumberFormat(document.documentElement.lang || "fr");
  const date = (value) => new Date(value).toLocaleString(document.documentElement.lang || "fr");
  let previewTimer, previewController, pollTimer, expiryTimer, elapsedTimer, stopped = false;
  let cancelling = false;
  let selection = null, previewVersion = 0, submitting = false, recovering = true;
  let current = null, active = false, statusController;
  function buttons() {
    if (generate) generate.disabled = !selection || submitting || active || recovering;
  }
  async function api(url, options = {}) {
    const response = await fetch(url, {credentials: "same-origin", cache: "no-store",
      ...options, headers: {"X-Session-Automatic": "1", ...options.headers}});
    if (response.redirected || response.status === 401 || response.status === 403) {
      const error = new Error(text.session); error.auth = true; throw error;
    }
    if (!response.headers.get("Content-Type")?.includes("application/json")) {
      const error = new Error(response.status === 404 ? text.expiredMessage : text.unavailable);
      error.status = response.status; throw error;
    }
    const data = await response.json();
    if (!response.ok) {
      const error = new Error(data.error || text.unavailable); error.status = response.status; throw error;
    }
    return data;
  }
  const scope = (projects) => `${number.format(projects.length)} ${text.projects} · ${projects.slice(0, 3).join(", ")}${projects.length > 3 ? "…" : ""}`;
  function pickerSummary(picker) {
    const checked = [...picker.querySelectorAll("input[type=checkbox]:checked")];
    picker.querySelector("[data-picker-summary]").textContent = checked.length === 1
      ? checked[0].closest("label").textContent.trim()
      : checked.length ? `${checked.length} ${text.selected}` : text.none;
  }
  for (const picker of app.querySelectorAll("[data-export-picker]")) {
    const search = picker.querySelector("[data-picker-search]");
    const labels = [...picker.querySelectorAll(".export-picker-list label")];
    search.addEventListener("input", () => {
      const query = search.value.toLocaleLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "");
      labels.forEach(label => {
        label.hidden = !label.textContent.toLocaleLowerCase().normalize("NFD")
          .replace(/[\u0300-\u036f]/g, "").includes(query);
      });
      picker.querySelector("[data-picker-empty]").hidden = labels.some(label => !label.hidden);
    });
    for (const action of ["select", "clear"]) {
      picker.querySelector(`[data-picker-${action}]`).addEventListener("click", () => {
        labels.forEach(label => {
          if (action === "clear" || !label.hidden) label.querySelector("input").checked = action === "select";
        });
        pickerSummary(picker); changed();
      });
    }
    picker.addEventListener("change", () => pickerSummary(picker));
    pickerSummary(picker);
  }
  document.addEventListener("click", event => {
    app.querySelectorAll("[data-export-picker][open]").forEach(picker => {
      if (!picker.contains(event.target)) picker.open = false;
    });
  });
  app.addEventListener("keydown", event => {
    if (event.key === "Escape") {
      const picker = event.target.closest("[data-export-picker]");
      if (picker?.open) { picker.open = false; picker.querySelector("summary").focus(); }
    }
  });
  function changed() {
    if (!form) return;
    selection = null; ++previewVersion; buttons();
    clearTimeout(previewTimer); previewController?.abort();
    const all = form.querySelector("[name=mode]:checked").value === "portfolio";
    $("export-scope").disabled = all;
    app.querySelectorAll("[data-export-picker] summary").forEach(summary => {
      summary.tabIndex = all ? -1 : 0;
      summary.setAttribute("aria-disabled", String(all));
    });
    if (all) app.querySelectorAll("[data-export-picker][open]").forEach(p => { p.open = false; });
    $("preview-metrics").setAttribute("aria-busy", "true");
    $("preview-message").textContent = text.loading;
    $("project-count").textContent = $("row-count").textContent = "—";
    $("preview-scope").textContent = "";
    $("partial-warning").hidden = true;
    previewTimer = setTimeout(preview, 300);
  }
  async function preview() {
    const version = previewVersion;
    previewController = new AbortController();
    const params = new URLSearchParams();
    for (const [key, value] of new FormData(form)) if (key !== "csrfmiddlewaretoken") params.append(key, value);
    try {
      const data = await api(`${app.dataset.preview}?${params}`, {
        signal: AbortSignal.any([previewController.signal, AbortSignal.timeout(15000)])});
      if (version !== previewVersion || stopped) return;
      selection = data.selection;
      $("project-count").textContent = number.format(data.projects.length);
      $("row-count").textContent = number.format(data.counts.total);
      $("preview-scope").textContent = scope(data.projects);
      $("preview-message").textContent = "";
      $("partial-warning").hidden = !data.partial;
    } catch (error) {
      if (version !== previewVersion || error.name === "AbortError" || stopped) return;
      $("preview-message").textContent = error.status || error.auth ? error.message : text.unavailable;
    } finally {
      if (version === previewVersion) { $("preview-metrics").setAttribute("aria-busy", "false"); buttons(); }
    }
  }
  function show(job) {
    if (stopped) return;
    current = job; clearTimeout(pollTimer); clearTimeout(expiryTimer); clearInterval(elapsedTimer);
    const expired = job?.state === "READY" && (!job.download_url || new Date(job.expires_at) <= new Date());
    const state = expired ? "EXPIRED" : job?.state === "RUNNING" && job.cancel_requested_at
      ? "CANCELLING" : job?.state || "EMPTY";
    const key = {WAITING: "waiting", RUNNING: "running", READY: "ready", FAILED: "failed", EXPIRED: "expired", EMPTY: "empty", CANCELLING: "cancelling", CANCELLED: "cancelled"}[state];
    active = ["WAITING", "RUNNING", "CANCELLING"].includes(state);
    app.querySelector(".export-tracking").dataset.state = state;
    $("state-label").textContent = text[key];
    $("state-title").textContent = state === "READY" ? job.filename : text[key];
    $("state-message").textContent = (state === "FAILED" ? job.error : "") || text[`${key}Message`];
    $("export-progress").hidden = !active;
    $("line-progress").hidden = !["RUNNING", "CANCELLING"].includes(state);
    $("export-cancel").hidden = !["WAITING", "RUNNING"].includes(state) || !job?.cancel_url;
    $("export-cancel").disabled = cancelling;
    $("waiting-warning").hidden = true;
    if (active) {
      $("live-start-label").textContent = job.started_at ? text.started : text.created;
      $("live-start").textContent = date(job.started_at || job.created_at);
      $("live-phase").textContent = state === "WAITING" ? "" : text[job.phase] || text.PREPARING;
      const bar = $("live-bar");
      if (job.total_rows != null) {
        const percent = job.progress_percent ?? 100 * job.processed_rows / job.total_rows;
        $("live-count").textContent = `${text.rowProgress} : ${number.format(job.processed_rows)} / ${number.format(job.total_rows)} · ${number.format(percent)} %`;
        bar.value = percent;
      } else {
        $("live-count").textContent = text.PREPARING; bar.removeAttribute("value");
      }
      const observed = Date.now(), elapsed = job.elapsed_seconds ?? Math.max(0, (observed - new Date(job.started_at || job.created_at)) / 1000);
      function tick() {
        const seconds = Math.floor(elapsed + (Date.now() - observed) / 1000);
        $("live-elapsed").textContent = duration(seconds);
        $("waiting-warning").hidden = state !== "WAITING" || seconds < (job.waiting_warning_seconds || 120);
        $("waiting-warning").textContent = text.waitingWarning;
      }
      tick();
      if (!document.hidden) elapsedTimer = setInterval(tick, 1000);
    }
    const details = $("file-details"); details.replaceChildren(); details.hidden = state !== "READY";
    if (state === "READY") {
      const size = new Intl.NumberFormat(document.documentElement.lang || "fr", {style: "unit", unit: "megabyte", maximumFractionDigits: 2}).format(job.size / 1000000);
      const rows = [[text.scope, scope(job.projects)], [text.size, size],
        [text.generated, date(job.generated_at || job.created_at)], [text.expires, date(job.expires_at)]];
      if (job.total_rows != null) rows.push([text.rows, number.format(job.processed_rows)]);
      if (job.started_at && job.finished_at) rows.push([text.duration, duration(job.elapsed_seconds)]);
      for (const [label, value] of rows) {
        const row = document.createElement("div"), dt = document.createElement("dt"), dd = document.createElement("dd");
        dt.textContent = label; dd.textContent = value; row.append(dt, dd); details.append(row);
      }
      expiryTimer = setTimeout(() => show(job), Math.max(0, new Date(job.expires_at) - Date.now()) + 50);
    }
    const link = $("export-download"); link.hidden = state !== "READY";
    if (state === "READY") { link.href = job.download_url; link.setAttribute("download", job.filename); }
    else link.removeAttribute("href");
    $("export-retry").hidden = !["FAILED", "EXPIRED", "CANCELLED"].includes(state) || !form;
    $("status-refresh").hidden = true;
    if (active && !stopped && !document.hidden) pollTimer = setTimeout(refresh, 5000);
    buttons();
  }
  function duration(seconds) {
    const value = Math.max(0, Math.floor(seconds || 0));
    return `${Math.floor(value / 3600).toString().padStart(2, "0")}:${Math.floor(value / 60 % 60).toString().padStart(2, "0")}:${(value % 60).toString().padStart(2, "0")}`;
  }
  async function refresh() {
    clearTimeout(pollTimer); statusController?.abort(); statusController = new AbortController();
    const expected = current;
    try {
      const data = await api(current?.status_url || app.dataset.current, {
        signal: AbortSignal.any([statusController.signal, AbortSignal.timeout(15000)])});
      if (stopped || current !== expected) return;
      show("export" in data ? data.export : data);
      recovering = false; buttons();
    } catch (error) {
      if (error.name === "AbortError" || stopped) return;
      if (error.status === 404) { show(null); $("state-message").textContent = text.expiredMessage; }
      else {
        $("state-message").textContent = error.auth ? text.session : text.refresh;
        $("status-refresh").hidden = false;
        $("export-download").hidden = true;
        if (error.auth) { selection = null; buttons(); }
      }
    }
  }
  if (form) {
    form.addEventListener("change", changed);
    form.addEventListener("reset", event => {
      event.preventDefault();
      form.querySelector('[name=mode][value=portfolio]').checked = true;
      form.querySelector('[name=matrix]').value = "";
      app.querySelectorAll('[data-export-picker] input[type=checkbox]').forEach(input => { input.checked = false; });
      app.querySelectorAll('[data-picker-search]').forEach(input => { input.value = ""; input.dispatchEvent(new Event("input")); });
      app.querySelectorAll('[data-export-picker]').forEach(pickerSummary); changed();
    });
    form.addEventListener("submit", async event => {
      event.preventDefault();
      if (!selection || submitting || active || recovering) return;
      submitting = true; buttons(); $("create-message").hidden = true;
      const body = new FormData(); body.set("selection", selection);
      body.set("csrfmiddlewaretoken", form.querySelector('[name=csrfmiddlewaretoken]').value);
      try {
        const job = await api(app.dataset.create, {method: "POST", body, signal: AbortSignal.timeout(15000)});
        show(job);
      } catch (error) {
        $("create-message").textContent = error.status || error.auth ? error.message : text.unknown;
        $("create-message").hidden = false;
        if (error.auth) selection = null;
        if (!error.status && !error.auth) { recovering = true; await refresh(); }
        if (error.status === 409) { selection = null; changed(); await refresh(); }
      } finally { submitting = false; buttons(); }
    });
    changed();
  }
  $("status-refresh").addEventListener("click", refresh);
  $("export-cancel-form").addEventListener("submit", async event => {
    event.preventDefault();
    if (cancelling || !current?.cancel_url || !window.confirm(text.cancelConfirm)) return;
    cancelling = true; $("export-cancel").disabled = true; $("cancel-message").hidden = true;
    statusController?.abort(); clearTimeout(pollTimer);
    const body = new FormData($("export-cancel-form"));
    try {
      const job = await api(current.cancel_url, {method: "POST", body, signal: AbortSignal.timeout(15000)});
      show(job);
    } catch (error) {
      $("cancel-message").textContent = error.status || error.auth ? error.message : text.unavailable;
      $("cancel-message").hidden = false;
      await refresh();
    } finally { cancelling = false; $("export-cancel").disabled = false; }
  });
  $("export-retry").addEventListener("click", () => {
    changed(); $("export-generate").scrollIntoView({block: "center"}); $("export-generate").focus();
  });
  $("export-download").addEventListener("click", async event => {
    event.preventDefault();
    if ($( "export-download").getAttribute("aria-busy") === "true") return;
    $("export-download").setAttribute("aria-busy", "true");
    await refresh();
    if (!$("export-download").hidden && current?.download_url) window.location.assign(current.download_url);
    $("export-download").removeAttribute("aria-busy");
  });
  document.addEventListener("visibilitychange", () => {
    clearTimeout(pollTimer); clearInterval(elapsedTimer);
    if (!document.hidden && !stopped) refresh();
  });
  window.addEventListener("pagehide", () => {
    stopped = true; clearTimeout(previewTimer); clearTimeout(pollTimer); clearTimeout(expiryTimer); clearInterval(elapsedTimer);
    previewController?.abort(); statusController?.abort();
  });
  window.addEventListener("pageshow", event => { if (event.persisted) { stopped = false; changed(); refresh(); } });
  refresh();
})();
