import { arrive, familySearch, lang, linkReadOnly, localize, moveTo, projectFileAction, recordActions, relatedPanel, tr } from "./family-ui.js";
import { panel, show } from "./shell.js";

localize();
familySearch();
const setRelated = relatedPanel();
const setRecordActions = recordActions();
const $ = selector => document.querySelector(selector);
const currency = new Map();
const idPattern = /^[A-Za-z0-9_-]{1,64}$/;

let catalog = null;
let catalogId = null;
let catalogChoice = "";
let selections = Object.create(null);
let catalogRevision = 0;
let propagationRevision = 0;
let resultRevision = 0;
let historyRevision = 0;

const num = value => {
  if (typeof value !== "string" || !value.includes("/")) return Number(value);
  const [numerator, denominator] = value.split("/");
  return Number(numerator) / Number(denominator);
};
const esc = value => String(value ?? "").replace(/[&<>"']/g, character => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
})[character]);

function fmt(value, code = "EUR") {
  if (!currency.has(code)) currency.set(code, new Intl.NumberFormat(lang, { style: "currency", currency: code }));
  return currency.get(code).format(num(value));
}

async function api(path, body) {
  const response = await fetch(path, body ? {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  } : {});
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const message = lang === "en" ? "The operation could not be completed." : data.detail || response.statusText;
    throw Object.assign(Error(message), { status: response.status });
  }
  return data;
}

function request(extra = {}) {
  return { selections, ...(catalogId ? { catalog_id: catalogId } : { catalog }), ...extra };
}

function label(slot, id) {
  if (id === null) return tr("Vacío", "Empty");
  const option = catalog.slots.find(entry => entry.id === slot)?.options.find(entry => entry.id === id);
  return option?.label ?? id;
}

function clearResult() {
  resultRevision++;
  $("#out").replaceChildren();
  $("#result-pane").hidden = true;
  show("board");
}

function setAddress(type, id, uri, title, syncHash = true) {
  const address = id ? `#/${type}/${id}` : "";
  if (syncHash && location.hash !== address) {
    window.history.replaceState(null, "", address || location.pathname + location.search);
  }
  setRecordActions(uri);
  setRelated(uri, title);
}

function showError(error) {
  $("#catalog-error").hidden = false;
  $("#catalog-error-message").textContent = error.status === 404
    ? tr("Este elemento ya no está", "This item is no longer available")
    : tr("No se pudo abrir el elemento. Vuelve a intentarlo desde la lista.", "Could not open the item. Try again from the list.");
  moveTo($("#catalog-error"));
}

async function loadList() {
  const [examples, saved] = await Promise.all([api("/api/configurator/examples"), api("/api/configurator/catalogs")]);
  $("#cat").replaceChildren(
    ...examples.map(item => new Option(`${item.name} (${tr("ejemplo", "example")})`, `ex:${item.id}`)),
    ...saved.map(item => new Option(`${item.name}, ${item.created}`, `db:${item.id}`)),
  );
}

async function loadHistory() {
  const revision = ++historyRevision;
  const target = $("#config-history");
  try {
    const entries = await api("/api/records?kind=config_run");
    if (revision !== historyRevision) return;
    if (!entries.length) {
      target.textContent = tr("Todavía no hay configuraciones guardadas.", "There are no saved configurations yet.");
      return;
    }
    const list = document.createElement("ul");
    const day = new Intl.DateTimeFormat(lang, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
    for (const entry of entries) {
      if (!idPattern.test(entry.id)) continue;
      const row = list.appendChild(document.createElement("li"));
      const link = row.appendChild(document.createElement("a"));
      link.className = "h-fila";
      link.href = `#/run/${entry.id}`;
      const name = link.appendChild(document.createElement("span"));
      name.className = "h-crece";
      name.textContent = entry.name.replace(/ · (complete|repair)$/, (_, kind) => kind === "repair" ? tr(", reparada", ", repaired") : "").replaceAll(" · ", ", ");
      link.appendChild(document.createElement("small")).textContent = day.format(new Date(entry.created.replace(" ", "T") + "Z"));
      Object.assign(link.dataset, { hoardThing: entry.uri, hoardType: "table", hoardTitle: entry.name });
      link.setAttribute("aria-current", String(location.hash.startsWith(`#/run/${entry.id}`)));
      link.addEventListener("click", () => panel(null));
    }
    target.replaceChildren(list);
  } catch {
    if (revision !== historyRevision) return;
    target.textContent = tr("No se pudieron cargar las configuraciones guardadas.", "Could not load saved configurations.");
  }
}

function applyCatalog(value, id, choice, initial = {}) {
  catalog = value;
  catalogId = id;
  catalogChoice = choice;
  selections = Object.assign(Object.create(null), initial);
  $("#slot-query").value = "";
  $("#slot-pending").checked = false;
  $("#active-catalog").textContent = catalog.name;
  $("#active-catalog").hidden = false;
  $("#json").value = JSON.stringify(catalog, null, 2);
  $("#batch-size").value = catalog.batch_size ?? 1;
}

function setControls(inert) {
  for (const control of [$("#slots"), $("#slot-filters"), $("#catalog-actions"), $("#catalog-checks"), $("#batch-controls")]) control.inert = inert;
}

async function pick(choice, fromAddress = false) {
  const revision = ++catalogRevision;
  propagationRevision++;
  clearResult();
  setRelated(null);
  setControls(true);
  $("#catalog-error").hidden = true;
  $("#state").textContent = tr("Cargando catálogo…", "Loading catalog…");
  const id = choice.slice(3);
  const example = choice.startsWith("ex:");
  try {
    const saved = await api(`/api/configurator/${example ? "examples" : "catalogs"}/${encodeURIComponent(id)}`);
    if (revision !== catalogRevision) return;
    applyCatalog(example ? saved : saved.catalog, id, choice);
    $("#cat").value = choice;
    setAddress("catalog", example && !fromAddress ? null : id, saved.uri, catalog.name);
    if (fromAddress) arrive($("#active-catalog"), catalog.name);
    void refresh();
  } catch (error) {
    if (revision !== catalogRevision) return;
    $("#cat").value = catalogChoice;
    $("#state").textContent = "";
    showError(error);
  } finally {
    if (revision === catalogRevision) setControls(!catalog);
  }
}

function slotSearchText(text) {
  return text.toLocaleLowerCase(lang).normalize("NFD").replace(/\p{M}/gu, "");
}

function filterSlots() {
  const terms = slotSearchText($("#slot-query").value).trim().split(/\s+/).filter(Boolean);
  const pending = $("#slot-pending").checked;
  const rows = $("#slots").children;
  let visible = 0;
  catalog.slots.forEach((slot, index) => {
    const name = slotSearchText(slot.label + " " + slot.id);
    const hidden = (pending && Object.hasOwn(selections, slot.id)) || !terms.every(term => name.includes(term));
    rows[index].hidden = hidden;
    if (!hidden) visible++;
  });
  const count = $("#slot-count");
  if (visible) count.textContent = tr(visible + " de " + rows.length + " posiciones.", visible + " of " + rows.length + " positions.");
  else if (pending && !terms.length) count.textContent = tr("No quedan posiciones pendientes.", "No positions are pending.");
  else count.textContent = tr("No hay posiciones que coincidan.", "No positions match.");
}

// Every option of every position at once: what is chosen, what still fits and what it costs.
function renderBoard(rows, choose) {
  const body = $("#board").tBodies[0];
  const focused = body.contains(document.activeElement) ? document.activeElement.dataset.option : null;
  body.replaceChildren(...catalog.slots.map(slot => {
    const row = document.createElement("tr");
    const name = row.insertCell();
    name.textContent = slot.label;
    if (!slot.required) name.appendChild(document.createElement("small")).textContent = tr("opcional", "optional");
    const options = row.insertCell().appendChild(document.createElement("div"));
    options.className = "options";
    const known = rows.get(slot.id);
    for (const option of slot.options) {
      const button = options.appendChild(document.createElement("button"));
      const chosen = selections[slot.id] === option.id;
      const out = Boolean(known) && !known.viable.includes(option.id);
      button.type = "button";
      button.dataset.option = slot.id + "/" + option.id;
      button.append(option.label);
      const notes = [fmt(num(option.price) * (option.qty || 1) * (catalog.batch_size ?? 1), catalog.currency)];
      if (option.stock === 0) notes.push(tr("sin existencias", "out of stock"));
      button.appendChild(document.createElement("small")).textContent = notes.join(", ");
      button.classList.toggle("no", out);
      button.title = out ? tr("No encaja con lo elegido", "Does not fit what is chosen") : "";
      button.setAttribute("aria-pressed", String(chosen));
      button.onclick = () => choose(slot.id, chosen ? "__unset__" : option.id);
    }
    return row;
  }));
  if (focused) body.querySelector(`[data-option="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true });
  const picked = catalog.slots.filter(slot => selections[slot.id] !== undefined).length;
  $("#state-line").textContent = tr(`${picked} de ${catalog.slots.length} posiciones elegidas`, `${picked} of ${catalog.slots.length} positions chosen`);
}

function renderSlots(result) {
  const focused = document.activeElement?.dataset.slot;
  const rows = new Map((result?.slots || []).map(slot => [slot.slot, slot]));
  $("#slots").innerHTML = catalog.slots.map(slot => {
    const row = rows.get(slot.id);
    const viable = new Set(row?.viable || []);
    const cross = id => row && !viable.has(id) ? "✕ " : "";
    const empty = selections[slot.id] === null;
    const unset = slot.required ? tr("Sin elegir", "Unselected") : tr("Sin elegir (opcional)", "Unselected (optional)");
    const options = [`<option value="__unset__">${unset}</option>`];
    if (!slot.required) {
      options.push(`<option value="__none__" ${empty ? "selected" : ""}>${cross(null)}${tr("Vacío", "Empty")}</option>`);
    }
    for (const option of slot.options) {
      const price = fmt(num(option.price) * (option.qty || 1) * (catalog.batch_size ?? 1), catalog.currency);
      const stock = option.stock === 0 ? tr(", sin existencias", ", out of stock") : "";
      const selected = selections[slot.id] === option.id ? "selected" : "";
      options.push(`<option value="${esc(option.id)}" ${selected}>${cross(option.id)}${esc(option.label)}, ${price}${stock}</option>`);
    }
    const flag = selections[slot.id] !== undefined
      ? (row?.selection_ok === false ? '<span class="bad">✕</span>' : '<span class="good">✓</span>')
      : (row?.forced != null && row.viable.length === 1 ? '<span class="warn">!</span>' : "");
    const id = esc(slot.id);
    return `<div class="slot"><label for="s-${id}">${esc(slot.label)}</label>
      <select id="s-${id}" data-slot="${id}">${options.join("")}</select><span class="flag" aria-hidden="true">${flag}</span></div>`;
  }).join("");
  function choose(key, value) {
    if (value === "__unset__") delete selections[key];
    else selections[key] = value === "__none__" ? null : value;
    setAddress(null);
    clearResult();
    void refresh();
  }
  for (const select of $("#slots").querySelectorAll("select")) select.onchange = () => choose(select.dataset.slot, select.value);
  renderBoard(rows, choose);
  filterSlots();
  if (focused) {
    const former = document.getElementById("s-" + focused);
    if (former?.closest(".slot").hidden) {
      const row = former.closest(".slot");
      const remaining = [...$("#slots").children];
      const index = remaining.indexOf(row);
      const next = [...remaining.slice(index + 1), ...remaining.slice(0, index)].find(item => !item.hidden);
      (next?.querySelector("select") || $("#slot-count")).focus();
    } else former?.focus({ preventScroll: true });
  }
}

async function refresh() {
  const revision = ++propagationRevision;
  renderSlots();
  $("#state").textContent = tr("Comprobando elecciones…", "Checking selections…");
  try {
    const result = await api("/api/configurator/propagate", request());
    if (revision !== propagationRevision) return;
    renderSlots(result);
    const forced = result.slots.filter(slot => !slot.is_set && slot.viable.length === 1)
      .map(slot => `${catalog.slots.find(entry => entry.id === slot.slot).label}: ${label(slot.slot, slot.viable[0])}`);
    const state = document.createElement("span");
    state.className = result.status === "inconclusive" ? "warn" : result.consistent ? "good" : "bad";
    state.textContent = result.status === "inconclusive"
      ? tr("Algunas opciones no se pudieron comprobar a tiempo.", "Some options could not be checked in time.")
      : result.consistent ? tr("Las elecciones encajan.", "The selections are compatible.")
        : tr("Las elecciones no encajan entre sí.", "The selections conflict.");
    $("#state").replaceChildren(state);
    if (forced.length) {
      $("#state").append(` ${tr("Obligado", "Required")}: ${forced.join(", ")}`);
    }
  } catch (error) {
    if (revision !== propagationRevision) return;
    $("#state").textContent = error.message;
  }
}

const statuses = new Map([
  ["optimal", [tr("Óptimo", "Optimal"), "good"]],
  ["feasible", [tr("Válido, sin prueba de óptimo", "Feasible"), "warn"]],
  ["infeasible", [tr("Imposible", "Infeasible"), "bad"]],
  ["inconclusive", [tr("Sin respuesta a tiempo", "Inconclusive"), "warn"]],
]);
const statusPill = status => {
  const [text, color] = statuses.get(status) || [tr("Estado desconocido", "Unknown status"), "muted"];
  return `<span class="h-ins ${color}">${text}</span>`;
};

function conflicts(list = []) {
  return list.map(conflict => {
    const choices = conflict.selections.map(choice => {
      const slot = catalog.slots.find(entry => entry.id === choice.slot);
      return `<b>${esc(slot?.label)}</b>: ${esc(label(choice.slot, choice.option))}`;
    }).join(" + ");
    const rules = conflict.rules.map(rule => esc(rule.label)).join(", ");
    return `<div class="conf">${choices}<div class="muted">${rules}</div></div>`;
  }).join("");
}

function bomTable(bom) {
  if (!bom) return "";
  const total = tr("Total", "Total");
  const headings = [tr("Elemento", "Item"), tr("Opción", "Option"), tr("Ud.", "Qty"), tr("Precio", "Price"), total];
  return `<div class="bom-scroll" tabindex="0" role="region" aria-label="${tr("Lista de materiales", "Bill of materials")}">
    <table><thead><tr>${headings.map(title => `<th scope="col">${title}</th>`).join("")}</tr></thead><tbody>
    ${bom.lines.map((line, index) => `<tr data-bom-part="${index + 1}" tabindex="-1"><td>${esc(line.slot_label)}</td><td>${esc(line.label)}</td>
      <td class="n">${esc(line.qty)}</td><td class="n">${fmt(line.unit_price, bom.currency)}</td>
      <td class="n">${fmt(line.total, bom.currency)}</td></tr>`).join("")}
    </tbody><tfoot><tr><th colspan="4">${total}</th><td class="n">${fmt(bom.total, bom.currency)}</td></tr></tfoot></table></div>`;
}

function resultMarkup(result) {
  const status = statusPill(result.status);
  switch (result.operation) {
    case "complete":
      return `<h2>${tr("Configuración completa", "Completed configuration")} ${status}</h2>`
        + bomTable(result.bom)
        + (result.conflict ? `<p class="bad">${tr("No hay forma de completar con estas elecciones.", "These selections cannot be completed.")}</p>`
          + conflicts([result.conflict]) : "");
    case "repair": {
      const heading = `<h2>${tr("Reparación", "Repair")} ${status}</h2>`;
      if (!result.changes) return heading + `<p class="bad">${esc(tr(result.reason || "Sin solución", "No solution was found."))}</p>`;
      const changes = result.changes.map(change => {
        const slot = catalog.slots.find(entry => entry.id === change.slot);
        return `<li><b>${esc(slot?.label)}</b>: ${esc(label(change.slot, change.from))} → ${esc(label(change.slot, change.to))}</li>`;
      }).join("");
      return heading
        + (changes ? `<ul>${changes}</ul>` : `<p class="good">${tr("No hace falta cambiar nada.", "No changes are needed.")}</p>`)
        + (result.original_conflicts?.length ? `<h2>${tr("Conflictos de partida", "Original conflicts")}</h2>`
          + conflicts(result.original_conflicts) : "")
        + `<h2>${tr("Lista de materiales", "Bill of materials")}</h2>` + bomTable(result.bom);
    }
    case "explain":
      if (result.status === "feasible") return `<p class="good">${tr("Las elecciones encajan.", "The selections are compatible.")}</p>`;
      if (result.status === "inconclusive") return `<p class="warn">${tr("No se pudo decidir a tiempo.", "The search reached its time limit.")}</p>`;
      return `<h2>${tr("Conflictos mínimos", "Minimal conflicts")}</h2>
        <p>${tr("Quitar cualquiera de las elecciones de un bloque deshace su conflicto.", "Removing any selection from a group resolves its conflict.")}
        ${result.exhaustive ? "" : tr("Puede haber más conflictos.", "There may be more conflicts.")}</p>` + conflicts(result.conflicts);
    case "verify": {
      const agreement = value => value ? tr("Coincide", "Agrees") : tr("Discrepa", "Disagrees");
      const summary = result.agrees ? tr("El motor y la enumeración coinciden.", "The solver and enumeration agree.")
        : tr("El motor y la enumeración discrepan.", "The solver and enumeration disagree.");
      return `<h2>${tr("Comprobación independiente", "Independent check")}</h2>
        <p class="${result.agrees ? "good" : "bad"}">${summary}</p>
        <p>${Number(result.space).toLocaleString(lang)} ${tr("combinaciones revisadas.", "combinations checked.")}
        ${tr("Completar", "Complete")}: ${agreement(result.complete.agrees)}, ${tr("Reparar", "Repair")}: ${agreement(result.repair.agrees)}.</p>`;
    }
  }
  return "";
}

function comparisonMarkup({ base, variant, total_delta, changes }) {
  const title = tr("Configuración de referencia", "Reference configuration");
  const current = tr("Configuración actual", "Current configuration");
  const total = item => esc(fmt(item.total, item.currency)) + ", " +
    esc(item.batch_size) + " " + tr("ud.", "units");
  const summary = '<p><a href="#/run/' + esc(base.id) + '">' + title + '</a>: ' +
    total(base) + "<br>" + current + ": " + total(variant) + "</p>";
  const delta = total_delta == null ? "" : "<p>" + tr("Diferencia total", "Total difference") + ": " +
    esc(fmt(total_delta, variant.currency)) + "</p>";
  if (!changes.length) {
    return summary + delta + "<p>" + tr("La lista de materiales coincide.", "The bill of materials is identical.") + "</p>";
  }
  function entry(line, currency) {
    return line
      ? esc(line.label) + " × " + esc(line.qty) + "<br>" + esc(fmt(line.total, currency))
      : tr("Sin componente", "No component");
  }
  const lines = changes.map(change => '<tr><th scope="row">' + esc(change.label) + "</th><td>" +
    entry(change.base, base.currency) + "</td><td>" + entry(change.variant, variant.currency) + "</td></tr>").join("");
  return summary + delta + '<div class="material-diff"><table><thead><tr><th scope="col">' +
    tr("Elemento", "Item") + '</th><th scope="col">' + tr("Referencia", "Reference") +
    '</th><th scope="col">' + tr("Actual", "Current") +
    "</th></tr></thead><tbody>" + lines + "</tbody></table></div>";
}

function materialsComparison(id) {
  const panel = document.createElement("details");
  panel.className = "material-comparison";
  const heading = document.createElement("summary");
  heading.textContent = tr("Comparar materiales", "Compare materials");
  const label = document.createElement("label");
  const select = document.createElement("select");
  select.disabled = true;
  label.append(tr("Configuración de referencia", "Reference configuration"), select);
  const state = document.createElement("p");
  state.setAttribute("role", "status");
  const results = document.createElement("div");
  let choicesLoaded = false;
  let revision = 0;
  panel.ontoggle = async () => {
    if (!panel.open || choicesLoaded) return;
    state.textContent = tr("Cargando configuraciones…", "Loading configurations…");
    try {
      const runs = (await api("/api/configurator/material-runs")).filter(run => run.id !== id);
      choicesLoaded = true;
      select.replaceChildren(new Option(tr("Elige una configuración", "Choose a configuration"), ""));
      for (const run of runs) {
        select.append(new Option([run.name, fmt(run.total, run.currency), run.created + " UTC"].join(", "), run.id));
      }
      select.disabled = !runs.length;
      state.textContent = runs.length ? "" : tr("Guarda otra configuración con materiales para compararlas.",
        "Save another configuration with materials to compare them.");
    } catch {
      state.textContent = tr("No se pudieron cargar las configuraciones. Vuelve a abrir la comparación.",
        "Could not load configurations. Reopen the comparison to retry.");
    }
  };
  select.onchange = async () => {
    const current = ++revision;
    results.replaceChildren();
    state.textContent = "";
    if (!select.value) return;
    state.textContent = tr("Comparando materiales…", "Comparing materials…");
    try {
      const query = new URLSearchParams({ base_id: select.value });
      const result = await api("/api/configurator/material-runs/" + encodeURIComponent(id) + "/compare?" + query);
      if (current !== revision) return;
      results.innerHTML = comparisonMarkup(result);
      state.textContent = "";
    } catch {
      if (current === revision) state.textContent = tr("No se pudieron comparar los materiales.",
        "Could not compare materials.");
    }
  };
  panel.append(heading, label, state, results);
  return panel;
}

function preparationLotForm(id) {
  const panel = document.createElement("details");
  panel.className = "workshop-lot";
  const summary = document.createElement("summary");
  summary.textContent = tr("Crear lote de taller", "Create workshop lot");
  const form = document.createElement("form");
  const dateLabel = document.createElement("label");
  const date = document.createElement("input");
  date.type = "date";
  dateLabel.append(tr("Fecha solicitada (opcional)", "Requested date (optional)"), date);
  const projectLabel = document.createElement("label");
  const project = document.createElement("select");
  project.append(new Option(tr("Sin proyecto", "No project"), ""));
  projectLabel.append(tr("Proyecto de Atlas (opcional)", "Atlas project (optional)"), project);
  const projectStatus = document.createElement("p");
  projectStatus.setAttribute("role", "status");
  projectStatus.className = "muted";
  let projectsReady = false;
  panel.ontoggle = async () => {
    if (!panel.open || projectsReady || project.disabled) return;
    project.disabled = true;
    projectStatus.textContent = tr("Cargando proyectos…", "Loading projects…");
    try {
      const results = await api("/api/atlas/projects");
      if (!results.ok) throw Error();
      for (const item of results.items) project.append(new Option(item.name, item.id));
      projectsReady = true;
      projectStatus.textContent = results.items.length ? "" : tr("Todavía no hay proyectos.", "There are no projects yet.");
    } catch {
      projectStatus.textContent = tr("No se pudieron cargar los proyectos.", "Could not load projects.");
    } finally {
      project.disabled = false;
    }
  };

  const create = document.createElement("button");
  create.type = "submit";
  create.textContent = tr("Crear y abrir lote", "Create and open lot");
  const status = document.createElement("p");
  status.className = "muted";
  status.setAttribute("role", "status");
  form.append(dateLabel, projectLabel, create);
  form.onsubmit = async event => {
    event.preventDefault();
    create.disabled = true;
    status.textContent = tr("Creando el lote…", "Creating the lot…");
    try {
      const lot = await api("/api/records/" + encodeURIComponent(id) + "/preparation/lot", {
        requested_by: date.value || null, project_id: project.value || null,
      });
      if (panel.isConnected) location.assign("/?" + new URLSearchParams({ lang }) + "#/record/" + encodeURIComponent(lot.id));
    } catch (error) {
      status.textContent = error.message;
    } finally {
      create.disabled = false;
    }
  };
  panel.append(summary, form, projectStatus, status);
  return panel;
}

function addMaterialAddresses(bom, id) {
  const panel = $("#out");
  const status = document.createElement("p");
  status.className = "material-address-status muted";
  status.setAttribute("role", "status");
  for (const row of panel.querySelectorAll("[data-bom-part]")) {
    const part = row.dataset.bomPart;
    const title = bom.lines[Number(part) - 1].slot_label;
    const address = "hoard://dantzig/configuration/" + id + "/part/" + part;
    const copy = document.createElement("button");
    copy.type = "button";
    copy.className = "bom-part-address";
    copy.textContent = tr("Copiar dirección", "Copy address");
    copy.setAttribute("aria-label", tr("Copiar dirección de ", "Copy address for ") + title);
    copy.onclick = async () => {
      try {
        await navigator.clipboard.writeText(address);
        status.textContent = tr("Dirección de la pieza copiada.", "Part address copied.");
      } catch {
        status.textContent = address;
        moveTo(status);
      }
    };
    row.cells[0].append(copy);
  }
  status.tabIndex = -1;
  panel.append(status);
}

function materialsDownload(result, id) {
  if (!result.bom) return;
  const link = document.createElement("a");
  link.textContent = tr("Descargar materiales CSV", "Download materials CSV");
  link.href = "/api/records/" + encodeURIComponent(id) + "/table.csv";
  link.download = "";
  $("#out").append(link, projectFileAction(id));
  if (result.bom.lines.length) {
    addMaterialAddresses(result.bom, id);
    const plan = document.createElement("a");
    const params = new URLSearchParams({ lang, configuration: id });
    plan.href = "/?" + params;
    plan.textContent = tr("Planificar preparación", "Plan preparation");
    $("#out").append(plan, preparationLotForm(id));
  }
  $("#out").append(materialsComparison(id));
}

async function act(operation) {
  const revision = ++resultRevision;
  setAddress(null);
  $("#out").textContent = tr("Calculando…", "Calculating…");
  $("#result-pane").hidden = false;
  show("result");
  try {
    const result = await api(`/api/configurator/${operation}`, request({ save: operation === "complete" || operation === "repair" }));
    if (revision !== resultRevision) return;
    $("#out").innerHTML = resultMarkup(result);
    if (result.record_id && idPattern.test(result.record_id)) {
      materialsDownload(result, result.record_id);
      setAddress("run", result.record_id, result.uri, catalog.name);
      void loadHistory();
    }
    if (result.configuration) {
      selections = Object.assign(Object.create(null), result.configuration);
      void refresh();
    }
  } catch (error) {
    if (revision === resultRevision) $("#out").textContent = error.message;
  }
}

async function openSavedRun(id, part = null) {
  const revision = ++catalogRevision;
  propagationRevision++;
  clearResult();
  setRelated(null);
  setControls(true);
  $("#catalog-error").hidden = true;
  try {
    const saved = await api(`/api/records/${encodeURIComponent(id)}`);
    if (revision !== catalogRevision) return;
    if (saved.kind !== "config_run") throw Object.assign(Error(), { status: 404 });
    const choice = [...$("#cat").options].find(option => option.value.slice(3) === saved.catalog_id)?.value || "";
    applyCatalog(saved.catalog, null, choice, saved.result.configuration || saved.selections);
    $("#cat").value = choice;
    renderSlots();
    $("#state").textContent = "";
    $("#result-pane").hidden = false;
    show("result");
    $("#out").innerHTML = resultMarkup(saved.result);
    materialsDownload(saved.result, id);
    const row = part && [...$("#out").querySelectorAll("[data-bom-part]")].find(item => item.dataset.bomPart === part);
    setAddress("run", id, saved.uri, saved.catalog.name, !row);
    if (row) {
      arrive(row, saved.result.bom.lines[Number(part) - 1].slot_label);
    } else {
      arrive($("#out"), saved.catalog.name);
      if (part) $("#state").textContent = tr("La pieza no figura en esta lista de materiales.", "That part is not in this bill of materials.");
    }
  } catch (error) {
    if (revision === catalogRevision) showError(error);
  } finally {
    if (revision === catalogRevision) setControls(!catalog);
  }
}

async function openRoute() {
  const route = /^#\/(catalog|run)\/([A-Za-z0-9_-]{1,64})(?:\?(.*))?$/.exec(location.hash);
  if (!route) return false;
  if (route[1] === "run") await openSavedRun(route[2], new URLSearchParams(route[3]).get("part"));
  else {
    const choice = [...$("#cat").options].find(option => option.value.slice(3) === route[2])?.value;
    await pick(choice || `db:${route[2]}`, true);
  }
  return true;
}

$("#batch-size").onchange = event => {
  const size = event.target.valueAsNumber;
  const previous = catalog.batch_size ?? 1;
  if (!event.target.validity.valid || !Number.isInteger(size)) {
    event.target.value = previous;
    return;
  }
  if (size === previous) return;
  catalog = { ...catalog, batch_size: size };
  catalogId = null;
  const editor = $("#json");
  try {
    const draft = JSON.parse(editor.value);
    if (draft && !Array.isArray(draft) && typeof draft === "object") {
      editor.value = JSON.stringify({ ...draft, batch_size: size }, null, 2);
    }
  } catch {
    // Leave malformed JSON in the editor so the user can finish correcting it.
  }
  setAddress(null);
  clearResult();
  void refresh();
};
$("#slot-query").oninput = filterSlots;
$("#slot-pending").onchange = filterSlots;
$("#cat").onchange = event => pick(event.target.value);
for (const operation of ["complete", "repair", "explain", "verify"]) $("#b-" + operation).onclick = () => act(operation);
$("#b-clear").onclick = () => {
  selections = Object.create(null);
  setAddress(null);
  clearResult();
  void refresh();
};
$("#json").oninput = () => setAddress(null);
$("#b-save").onclick = async () => {
  const revision = catalogRevision;
  const button = $("#b-save");
  button.disabled = true;
  try {
    const body = JSON.parse($("#json").value);
    const saved = await api("/api/configurator/catalogs", body);
    $("#save-msg").textContent = tr("Guardado.", "Saved.");
    if (revision !== catalogRevision) return;
    await loadList();
    if (revision === catalogRevision) await pick(`db:${saved.id}`);
  } catch (error) {
    $("#save-msg").textContent = error.message;
  } finally {
    button.disabled = false;
  }
};
$("#back-to-list").onclick = event => {
  event.preventDefault();
  $("#catalog-error").hidden = true;
  setAddress(null);
  moveTo($("#saved-configurations"));
};

linkReadOnly($("#out"));
linkReadOnly($("#active-catalog"));
linkReadOnly($("#record-actions"));
window.addEventListener("hashchange", openRoute);
void loadHistory();
try {
  await loadList();
  if (!await openRoute() && $("#cat").value) await pick($("#cat").value);
} catch (error) {
  showError(error);
}
