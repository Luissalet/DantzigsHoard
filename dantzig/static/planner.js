import { arrive, familySearch, lang, linkReadOnly, localize, moveTo, projectFileAction, recordActions, relatedPanel, tr } from "./family-ui.js";
import { panel, reviewViews, show } from "./shell.js";

localize();
familySearch();
const setRelated = relatedPanel();
const setRecordActions = recordActions();

const $ = (id) => document.getElementById(id);
const searchText = text => text.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLocaleLowerCase(lang);
const node = (tag, text, cls) => {
  const e = document.createElement(tag);
  if (text !== undefined) e.textContent = text;
  if (cls) e.className = cls;
  return e;
};
const labels = {
  optimal: tr("Óptimo demostrado", "Proven optimal"),
  feasible: tr("Plan factible", "Feasible plan"),
  infeasible: tr("Sin plan posible", "No feasible plan"),
  unknown: tr("Búsqueda inconclusa", "Inconclusive search"),
};
const UNIT_MINUTES = { min: 1, minuto: 1, minutos: 1, minute: 1, minutes: 1, m: 1, h: 60, hora: 60, horas: 60, hour: 60, hours: 60, d: 1440, dia: 1440, dias: 1440, day: 1440, days: 1440 };
const minutesOf = unit => UNIT_MINUTES[searchText(String(unit)).trim()];
// «635 minutos» reads as «10 h 35 min»; units that are not time stay as they are.
function span(value, unit) {
  const step = minutesOf(unit);
  if (value == null) return "—";
  if (!step || !Number.isFinite(value)) return `${value} ${unit}`;
  let left = Math.abs(value * step);
  if (!left) return "0 min";
  const parts = [];
  for (const [size, name] of [[1440, "d"], [60, "h"], [1, "min"]]) {
    const count = size === 1 ? left : Math.floor(left / size);
    left -= count * size;
    if (count) parts.push(`${count} ${name}`);
  }
  return (value < 0 ? "−" : "") + parts.join(" ");
}
// With a calendar, an instant is a date; without one, the time since the start.
function instant(plan, value, unit = plan.unit) {
  const step = minutesOf(unit);
  if (value == null) return "—";
  if (!plan.calendar?.start || !step) return span(value, unit);
  return new Intl.DateTimeFormat(lang, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })
    .format(new Date(new Date(plan.calendar.start).getTime() + value * step * 60000));
}
let problem,
  epoch = 0,
  runs = [],
  busy = false;
const setDuration = (job, resource, value) =>
  Object.defineProperty(job.durations, resource, {
    value,
    writable: true,
    enumerable: true,
    configurable: true,
  });
const setWindows = (resource, value, map = problem.unavailability) =>
  Object.defineProperty(map, resource, {
    value, writable: true, enumerable: true, configurable: true,
  });
const windows = (map, resource) =>
  map && Object.hasOwn(map, resource) ? map[resource] : [];
function calendarShape(map, fields) {
  return map === undefined || (map && typeof map === "object" && !Array.isArray(map) &&
    Object.values(map).every(items => Array.isArray(items) &&
      items.every(window => window && typeof window === "object" && fields.every(field => field in window))));
}
function editable(value) {
  return (
    value &&
    typeof value.name === "string" &&
    typeof value.unit === "string" &&
    Array.isArray(value.resources) &&
    value.resources.every((r) => typeof r === "string") &&
    calendarShape(value.unavailability, ["start", "end"]) &&
    calendarShape(value.recurring_unavailability, ["start", "end", "every", "repetitions"]) &&
    Array.isArray(value.jobs) &&
    value.jobs.every(
      (j) =>
        j &&
        typeof j.id === "string" &&
        j.durations &&
        typeof j.durations === "object" &&
        !Array.isArray(j.durations) &&
        Array.isArray(j.after),
    )
  );
}
const key = "dantzig.planner.v1";
// Hours, setups and the family on the machine follow a resource when it is renamed or removed (next = null).
function moveResource(resource, next) {
  for (const map of [problem.calendar?.weekly, problem.initial_family]) {
    if (!map || !Object.hasOwn(map, resource)) continue;
    if (next !== null) Object.defineProperty(map, next, { value: map[resource], writable: true, enumerable: true, configurable: true });
    delete map[resource];
  }
  if (!problem.setups) return;
  problem.setups = next === null ? problem.setups.filter(rule => rule.resource !== resource)
    : problem.setups.map(rule => rule.resource === resource ? { ...rule, resource: next } : rule);
}
function message(text, error = false) {
  $("notice").textContent = text;
  $("notice").className = error ? "error" : "";
  clearTimeout(message.timer);
  if (text && !error) message.timer = setTimeout(() => { if ($("notice").textContent === text) $("notice").textContent = ""; }, 7000);
}
async function api(path, body) {
  const response = await fetch(path, {
    method: body ? "POST" : "GET",
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data.detail;
    const error = Error(
      Array.isArray(detail)
        ? detail
            .map((x) => `${x.loc.slice(1).join(" / ")}: ${x.msg}`)
            .join("; ")
        : String(detail || tr("No se pudo completar la operación", "The operation could not be completed")),
    );
    error.status = response.status;
    throw error;
  }
  return data;
}
function stash() {
  try {
    localStorage.setItem(key, JSON.stringify(problem));
  } catch {
    message(
      tr("El navegador no pudo guardar el borrador. Puedes exportarlo como documento.", "The browser could not save the draft. You can export it as a document."),
      true,
    );
  }
}
// The plan being edited: saving writes over it and keeps the earlier version.
let editing = null;
function changed() {
  epoch++;
  runs = [];
  $("results").hidden = true;
  const plan = editing;
  setRecord(null);
  editing = plan;
  showSaving();
  message(tr("Borrador modificado. Calcula para obtener un plan actualizado.", "Draft edited. Calculate to update the plan."));
  stash();
  refreshLotJobReadiness();
}
function number(value) {
  if (value === "") return null;
  const parsed = Number(value);
  return Number.isSafeInteger(parsed) ? parsed : value;
}
function bind(input, read) {
  input.addEventListener("input", () => {
    input.setCustomValidity("");
    read(input.value);
    changed();
  });
}
function cellInput(row, value, label, type, update) {
  const td = node("td");
  const input = node("input");
  input.type = type;
  input.setAttribute("form", "planner");
  input.value = value ?? "";
  input.setAttribute("aria-label", label);
  if (type === "number") {
    input.min = "0";
    input.step = "1";
  }
  bind(input, update);
  td.append(input);
  row.append(td);
  return input;
}
const jobMode = $("single-job-view");
const jobSelector = $("job-selector");

function jobChoice(job, index) {
  return job.id || tr("Pedido ", "Job ") + (index + 1);
}

function showJobCard(index = jobSelector.selectedIndex) {
  const table = $("jobs");
  const rows = table.tBodies[0].rows;
  const selected = Math.max(0, Math.min(index, rows.length - 1));
  jobSelector.selectedIndex = rows.length ? selected : -1;
  table.classList.toggle("job-card", jobMode.checked);
  $("job-navigation").hidden = !jobMode.checked || !rows.length;
  $("job-previous").disabled = selected === 0;
  $("job-next").disabled = selected >= rows.length - 1;
  for (const row of rows) row.hidden = jobMode.checked && row.sectionRowIndex !== selected;
}

jobMode.checked = matchMedia("(max-width: 760px)").matches;
jobMode.onchange = jobSelector.onchange = () => showJobCard();
$("job-previous").onclick = () => showJobCard(jobSelector.selectedIndex - 1);
$("job-next").onclick = () => showJobCard(jobSelector.selectedIndex + 1);

const duplicatePanel = $("duplicate-jobs");
const duplicateSelection = $("duplicate-selection");
const duplicateAll = $("duplicate-all");
const duplicateApply = $("duplicate-apply");
const duplicateState = $("duplicate-state");
let duplicating = false;

function syncDuplicateControls() {
  const inputs = duplicateSelection.querySelectorAll("input");
  const count = duplicateSelection.querySelectorAll("input:checked").length;
  duplicateAll.disabled = !inputs.length || duplicating;
  duplicateAll.checked = count > 0 && count === inputs.length;
  duplicateAll.indeterminate = count > 0 && count < inputs.length;
  duplicateApply.disabled = !count || duplicating;
}

function renderDuplicateList() {
  if (!duplicatePanel.open) return;
  duplicateSelection.replaceChildren(...problem.jobs.map((job, index) => {
    const label = node("label");
    const input = node("input");
    input.type = "checkbox";
    input.value = String(index);
    label.append(input, node("span", jobChoice(job, index)));
    return label;
  }));
  duplicateState.textContent = problem.jobs.length ? "" : tr("Añade algún pedido para duplicarlo.", "Add a job to duplicate it.");
  syncDuplicateControls();
}

duplicatePanel.ontoggle = renderDuplicateList;
duplicateSelection.onchange = syncDuplicateControls;
duplicateAll.onchange = () => {
  for (const input of duplicateSelection.querySelectorAll("input")) input.checked = duplicateAll.checked;
  syncDuplicateControls();
};
duplicateApply.onclick = async () => {
  const offset = Number($("duplicate-offset").value);
  if (!Number.isSafeInteger(offset) || offset < 0) {
    duplicateState.textContent = tr("Introduce un desplazamiento entero a partir de cero.", "Enter a whole number of zero or more.");
    $("duplicate-offset").focus();
    return;
  }
  const picked = [...duplicateSelection.querySelectorAll("input:checked")];
  const job_ids = picked.map(input => problem.jobs[Number(input.value)].id);
  const version = epoch;
  const firstCopy = problem.jobs.length;
  duplicating = true;
  syncDuplicateControls();
  duplicateState.textContent = tr("Preparando copias…", "Preparing copies…");
  try {
    const result = await api("/api/orders/duplicate", { draft: problem, job_ids, offset });
    if (version !== epoch) {
      duplicateState.textContent = tr("El borrador cambió. Vuelve a añadir las copias.", "The draft changed. Add the copies again.");
      return;
    }
    duplicatePanel.open = false;
    install(result.draft);
    showJobCard(firstCopy);
    moveTo($("jobs").tBodies[0].rows[firstCopy].querySelector("input"));
    message(tr("Copias añadidas: ", "Copies added: ") + result.added.length + ".");
  } catch {
    duplicateState.textContent = tr("No se pudieron preparar las copias.", "Could not prepare copies.");
  } finally {
    duplicating = false;
    syncDuplicateControls();
  }
};

let revealingInvalidJob = false;
$("planner").addEventListener("invalid", event => {
  const row = event.target.closest("#jobs tbody tr");
  if (!row || !jobMode.checked || revealingInvalidJob) return;
  revealingInvalidJob = true;
  showJobCard(row.sectionRowIndex);
  setTimeout(() => { revealingInvalidJob = false; }, 0);
}, true);

function recurringControls(resource, periods) {
  const panel = node("div", undefined, "recurring-controls");
  const fields = [
    ["start", tr("Inicio", "Start"), 0], ["end", tr("Fin", "End"), 1],
    ["every", tr("Cada", "Every"), 1], ["repetitions", tr("Ocurrencias", "Occurrences"), 1],
  ];
  periods.forEach((period, index) => {
    const group = node("fieldset", undefined, "recurring-period");
    group.append(node("legend", tr("Serie ", "Series ") + (index + 1)));
    for (const [field, caption, min] of fields) {
      const label = node("label", caption);
      const input = node("input");
      input.type = "number";
      input.required = true;
      input.min = String(min);
      input.step = "1";
      input.value = period[field];
      bind(input, value => { period[field] = number(value); });
      label.append(input);
      group.append(label);
    }
    const remove = node("button", tr("Retirar serie", "Remove series"));
    remove.type = "button";
    remove.onclick = () => {
      periods.splice(index, 1);
      changed();
      render();
    };
    group.append(remove);
    panel.append(group);
  });
  const add = node("button", tr("Añadir cierre recurrente", "Add recurring closure"));
  add.type = "button";
  add.onclick = () => {
    setWindows(resource, [...periods, { start: 0, end: 1, every: 2, repetitions: 2 }], problem.recurring_unavailability);
    changed();
    render();
  };
  panel.append(add);
  return panel;
}

let visibleLot;
const lotCompare = $("lot-compare");
const repeatLotPanel = $("lot-repeat");
const repeatLotForm = $("lot-repeat-form");
const lotDeliveries = $("lot-deliveries");
const deliveryState = $("lot-delivery-status");
const deliveryLinks = $("lot-delivery-links");
const receiptRefresh = $("lot-receipt-refresh");
const coverageRefresh = $("lot-coverage-refresh");
const coverageStatus = $("lot-coverage-status");
const coverageList = $("lot-purchase-coverage");
const inventorySearch = $("lot-location-search");
const inventoryOptions = $("lot-location-options");
const inventoryStatus = $("lot-location-status");
let locationSearchRevision = 0;

inventorySearch.onsubmit = async event => {
  event.preventDefault();
  const version = ++locationSearchRevision;
  const query = $("lot-location-query").value.trim();
  const button = inventorySearch.querySelector("button");
  const reserve = $("lot-reserve");
  inventoryOptions.replaceChildren();
  if (!query) {
    inventoryStatus.textContent = tr("Escribe un nombre o una ruta.", "Enter a name or path.");
    return;
  }
  button.disabled = true;
  inventoryStatus.textContent = tr("Buscando ubicaciones…", "Looking up locations…");
  try {
    const data = await api("/api/lots/inventory-locations?" + new URLSearchParams({ query }));
    if (version !== locationSearchRevision) return;
    if (data.status === "unavailable") throw Error();
    inventoryStatus.textContent = data.locations.length ? ""
      : tr("No se encontraron ubicaciones.", "No locations found.");
    for (const location of data.locations) {
      const row = node("li");
      const choose = node("button", location.path);
      choose.type = "button";
      choose.onclick = () => {
        reserve.elements.uri.value = location.ref.uri;
        reserve.elements.revision.value = location.ref.revision;
        inventoryOptions.replaceChildren();
        inventoryStatus.textContent = tr("Ubicación elegida: ", "Selected location: ") + location.path;
        reserve.querySelector("button").focus();
      };
      row.append(choose);
      inventoryOptions.append(row);
    }
  } catch {
    if (version === locationSearchRevision) {
      inventoryStatus.textContent = tr("No se pudo consultar el inventario.", "Could not read the inventory.");
    }
  } finally {
    if (version === locationSearchRevision) button.disabled = false;
  }
};

function refHref(ref) {
  return ref.locator ? ref.uri + "#" + encodeURIComponent(ref.locator) : ref.uri;
}

// The line as the sender named it: "R1 · 10kΩ ±1 %".
function partName(part) {
  return part.label ? part.line_id + ", " + part.label : part.line_id;
}

function referenceLink(ref, title) {
  const link = node("a", title);
  link.href = refHref(ref);
  return link;
}

function lotRecordId(lot) {
  return lot?.plan?.uri.split("/").at(-1);
}

function lotEndpoint(lot) {
  return "/api/records/" + encodeURIComponent(lotRecordId(lot)) + "/lot/";
}

function lotInputs() {
  const values = field => Object.fromEntries([...$("lot-quantities").querySelectorAll("[data-" + field + "]")]
    .filter(input => input.value !== "").map(input => [input.dataset[field], input.valueAsNumber]));
  return { available: values("line"), arrival_by_line: values("arrival"),
    available_at: $("lot-available-at").valueAsNumber || 0, only_available: $("lot-only-available").checked,
    planning_start: $("lot-planning-start").value || null, variant_closures: lotClosures() };
}

function lotClosures() {
  return [...$("lot-closure-rows").children].map(row => ({
    resource: row.querySelector("select").value,
    start: row.querySelector("[data-start]").valueAsNumber,
    end: row.querySelector("[data-end]").valueAsNumber,
  }));
}

function addLotClosure({ resource = problem.resources[0], start = 0, end = 1 } = {}) {
  const row = node("div", undefined, "actions");
  const resourceLabel = node("label", tr("Recurso", "Resource"));
  const select = node("select");
  select.replaceChildren(...problem.resources.map(name => new Option(name, name)));
  select.value = resource;
  resourceLabel.append(select);
  row.append(resourceLabel);
  for (const [name, title, value, min] of [
    ["start", tr("Inicio", "Start"), start, 0],
    ["end", tr("Fin", "End"), end, 1],
  ]) {
    const label = node("label", title);
    const input = node("input");
    input.type = "number";
    input.min = min;
    input.step = "1";
    input.value = Number.isFinite(value) ? value : "";
    input.required = true;
    input.dataset[name] = "";
    label.append(input);
    row.append(label);
  }
  const remove = node("button", tr("Retirar cierre", "Remove closure"));
  remove.type = "button";
  remove.onclick = () => {
    row.remove();
    $("lot-add-closure").focus();
  };
  row.append(remove);
  $("lot-closure-rows").append(row);
  return select;
}

function restoreLotClosures(closures) {
  $("lot-closure-rows").replaceChildren();
  closures.forEach(addLotClosure);
}

$("lot-add-closure").onclick = () => addLotClosure().focus();

function syncLotArrivalFields() {
  const hide = $("lot-only-available").checked;
  for (const input of lotCompare.querySelectorAll("[data-arrival], #lot-available-at")) {
    input.disabled = hide;
    input.closest("label").hidden = hide;
  }
}

$("lot-only-available").onchange = syncLotArrivalFields;

const lotJobPanel = $("lot-job-readiness");
let lotJobRequest = 0;
let lotJobTimer;

function refreshLotJobReadiness() {
  const request = ++lotJobRequest;
  clearTimeout(lotJobTimer);
  if (!lotJobPanel.open || !visibleLot) return;
  const status = $("lot-job-readiness-status");
  const list = $("lot-job-readiness-list");
  lotJobTimer = setTimeout(async () => {
    status.textContent = tr("Comprobando pedidos…", "Checking orders…");
    try {
      const { blocked, job_count } = await api("/api/lots/readiness", { problem, available: lotInputs().available });
      if (request !== lotJobRequest) return;
      const number = new Intl.NumberFormat(lang);
      const jobButton = name => {
        const button = node("button", name);
        button.type = "button";
        button.onclick = () => arriveAtEditableJob(name);
        return button;
      };
      list.replaceChildren(...blocked.map(item => {
        const row = node("li");
        row.append(jobButton(item.job));
        if (item.parts.length) {
          row.append(", " + tr("Faltan ", "Missing ") + item.parts
            .map(part => partName(part) + " (" + number.format(part.missing) + " " + part.unit + ")").join(", "));
        }
        if (item.waiting_for.length) {
          row.append(", " + tr("Espera a ", "Waiting for "));
          item.waiting_for.forEach((name, index) => {
            if (index) row.append(", ");
            row.append(jobButton(name));
          });
        }
        return row;
      }));
      status.textContent = blocked.length
        ? tr(blocked.length + " de " + job_count + " pedidos pendientes de material",
          blocked.length + " of " + job_count + " orders waiting for materials")
        : tr("Ningún pedido está pendiente de material.", "No orders are waiting for materials.");
    } catch (error) {
      if (request !== lotJobRequest) return;
      list.replaceChildren();
      status.textContent = error.status === 422
        ? tr("Revisa los datos de los pedidos para comprobar las faltas.", "Check the order details to review shortages.")
        : tr("No se pudieron comprobar los pedidos. Vuelve a abrir la sección.", "Could not check the orders. Reopen this section.");
    }
  }, 180);
}

lotJobPanel.ontoggle = refreshLotJobReadiness;

function updateLotReadiness() {
  const rows = [...$("lot-quantities").children];
  const onlyShortages = $("lot-shortages-only").checked;
  let shortages = 0;
  for (const row of rows) {
    const input = row.querySelector("[data-line]");
    const required = Number(row.dataset.required);
    const available = input.valueAsNumber;
    const tolerance = Number.EPSILON * Math.max(Math.abs(required), Math.abs(available));
    const missing = !input.validity.valid || required - available > tolerance;
    if (missing) shortages++;
    row.hidden = onlyShortages && !missing && !row.contains(document.activeElement);
  }
  const status = $("lot-readiness");
  const text = shortages ? tr(shortages + " de " + rows.length + " piezas pendientes",
    shortages + " of " + rows.length + " parts pending")
    : tr("Todas las piezas están cubiertas.", "All parts are covered.");
  if (status.textContent !== text) status.textContent = text;
}

$("lot-shortages-only").onchange = updateLotReadiness;
$("lot-quantities").oninput = event => {
  if (event.target.dataset.line === undefined) return;
  updateLotReadiness();
  refreshLotJobReadiness();
};
$("lot-quantities").addEventListener("focusout", () => queueMicrotask(updateLotReadiness));

async function refreshLotDeliveries(lot, applyReservation = true, revealPending = false) {
  const { deliveries: available, reserved } = await api(lotEndpoint(lot) + "handoffs?summary=true");
  if (lot !== visibleLot) return;
  deliveryLinks.replaceChildren();
  const receipts = available.filter(item => item.response.status === "done");
  receiptRefresh.hidden = !receipts.some(item => item.operation === "track_purchase_lines");
  let hasPending = false;
  for (const { operation, request_id, response } of available) {
    const reserve = operation === "reserve_inventory";
    const title = reserve ? tr("Reserva de inventario", "Inventory reservation") : tr("Seguimiento de compras", "Purchase tracking");
    const item = node("li");
    if (response.status === "done" && response.result?.uri) {
      const link = referenceLink(response.result, reserve ? tr("Abrir reserva de inventario", "Open inventory reservation")
        : tr("Abrir seguimiento de compras", "Open purchase tracking"));
      item.append(link, ", " + tr("Confirmado · Revisión ", "Confirmed · Revision ") + response.result.revision);
      if (reserve) {
        const number = new Intl.NumberFormat(lang);
        const amounts = (response.details?.lines || []).filter(line => line.reserved > 0)
          .map(line => line.line_id + " " + number.format(line.reserved) + " " + line.unit);
        if (amounts.length) item.append(", " + amounts.join(", "));
      }
    } else {
      hasPending = true;
      const pending = response.status === "pending";
      item.append(node("strong", title), pending ? tr(", pendiente", ", pending") : tr(", fallido", ", failed"));
      const button = node("button", pending ? tr("Consultar envío", "Check delivery") : tr("Reintentar envío", "Retry delivery"));
      button.type = "button";
      button.setAttribute("aria-label", button.textContent + ", " + title);
      button.onclick = () => sendLotAction(lot, "handoffs/" + encodeURIComponent(request_id) + "/resume", {}, button, reserve);
      item.append(" ", button);
    }
    deliveryLinks.append(item);
  }
  if (revealPending && hasPending) lotDeliveries.open = true;
  if (Object.keys(reserved).length && applyReservation) {
    for (const input of $("lot-quantities").querySelectorAll("[data-line]")) {
      if (Object.hasOwn(reserved, input.dataset.line)) input.value = reserved[input.dataset.line];
    }
    updateLotReadiness();
    refreshLotJobReadiness();
  }
  for (const [operation, form] of [["reserve_inventory", $("lot-reserve")], ["track_purchase_lines", $("lot-purchases")]]) {
    const latest = available.find(item => item.operation === operation);
    if (!latest) continue;
    const fields = operation === "reserve_inventory"
      ? { ...latest.payload.location, uri: refHref(latest.payload.location) } : latest.payload;
    for (const field of operation === "reserve_inventory" ? ["uri", "revision"] : ["order_ref", "currency"]) {
      if (!form.elements[field].value && fields[field]) form.elements[field].value = fields[field];
    }
  }
}

receiptRefresh.onclick = coverageRefresh.onclick = refreshPurchaseReceipts;

async function refreshPurchaseReceipts() {
  if (receiptRefresh.disabled) return;
  const lot = visibleLot;
  const status = $("lot-receipt-status");
  const list = $("lot-receipt-lines");
  receiptRefresh.disabled = coverageRefresh.disabled = true;
  status.textContent = tr("Consultando recepciones…", "Reading purchase receipts…");
  coverageStatus.textContent = tr("Consultando compras…", "Checking purchase coverage…");
  try {
    const { shipments, unread, unread_lines, lines, coverage, sources } = await api(lotEndpoint(lot) + "purchase-receipts");
    if (lot !== visibleLot) return;
    const incomplete = new Set(unread_lines);
    const available = new Map(lines.filter(line => !incomplete.has(line.line_id)).map(line => [line.line_id, line.available]));
    for (const input of $("lot-quantities").querySelectorAll("[data-line]")) {
      if (available.has(input.dataset.line)) input.value = available.get(input.dataset.line);
    }
    updateLotReadiness();
    refreshLotJobReadiness();
    const number = new Intl.NumberFormat(lang);
    coverageList.replaceChildren(...coverage.map(line => {
      const quantity = amount => number.format(amount) + " " + line.unit;
      const row = node("li");
      row.append(node("strong", line.line_id), ", " +
        tr("Disponible: ", "Available: ") + quantity(line.available) +
        tr(", por recibir: ", ", awaiting receipt: ") + quantity(line.pending) +
        tr(", por comprar: ", ", still to order: ") + quantity(line.uncovered));
      if (line.checking) row.append(tr(", por confirmar: ", ", awaiting confirmation: ") + quantity(line.checking));
      const evidence = sources?.[line.line_id] || [];
      if (evidence.length) {
        const links = node("ul");
        for (const source of evidence) {
          const entry = node("li");
          if (source.kind === "reservation") {
            entry.append(referenceLink(source.ref, tr("Abrir reserva", "Open reservation")),
              ", " + quantity(source.reserved));
          } else {
            const order = [tr("Abrir envío", "Open shipment"), source.order_ref].filter(Boolean).join(", ");
            entry.append(referenceLink(source.ref, order), ", " + tr("Recibido: ", "Received: ") + quantity(source.received) +
              tr(", por recibir: ", ", awaiting receipt: ") + quantity(source.pending));
          }
          links.append(entry);
        }
        row.append(links);
      }
      return row;
    }));
    coverageStatus.textContent = unread.length
      ? tr("Hay envíos que no se han podido consultar.", "Some shipments could not be read.")
      : tr("Cobertura actualizada.", "Purchase coverage updated.");
    const date = new Intl.DateTimeFormat(lang, { dateStyle: "medium", timeStyle: "short" });
    const receiptShipments = new Set(lines.flatMap(line => (line.receipts || []).map(receipt => receipt.ref.uri)));
    const targets = new Map(await Promise.all([...receiptShipments].map(async uri => {
      const target = await api("/api/family/open?" + new URLSearchParams({ uri })).catch(() => null);
      return [uri, target?.ok ? target.url : null];
    })));
    if (lot !== visibleLot) return;
    list.replaceChildren(...lines.map(line => {
      const row = node("li", line.line_id + ", " + tr("Recibido: ", "Received: ") +
        number.format(line.received) + " " + line.unit + tr(", por recibir: ", ", still to receive: ") +
        number.format(line.pending) + " " + line.unit);
      if (line.receipts?.length) {
        const receipts = node("ul");
        for (const receipt of line.receipts) {
          const item = node("li");
          const timestamp = date.format(new Date(receipt.received_at));
          const label = [tr("Recepción", "Receipt"), timestamp, receipt.order_ref].filter(Boolean).join(", ");
          const target = targets.get(receipt.ref.uri);
          const link = target && receipt.path ? node("a", label) : referenceLink(receipt.ref, label);
          if (target && receipt.path) {
            link.href = new URL(receipt.path, target).href;
            link.target = "_blank";
            link.rel = "noopener";
          }
          item.append(link, ", " + number.format(receipt.quantity) + " " + line.unit);
          receipts.append(item);
        }
        row.append(receipts);
      }
      return row;
    }));
    status.textContent = unread.length
      ? tr("Hay envíos que no se han podido consultar.", "Some shipments could not be read.")
      : shipments.length ? tr("Disponibilidad actualizada.", "Availability updated.")
        : tr("Todavía no hay compras en seguimiento.", "There are no tracked purchases yet.");
  } catch {
    if (lot === visibleLot) {
      status.textContent = tr("No se pudieron consultar las recepciones.", "Could not read purchase receipts.");
      coverageStatus.textContent = tr("No se pudo consultar la cobertura.", "Could not check purchase coverage.");
    }
  } finally {
    receiptRefresh.disabled = coverageRefresh.disabled = false;
  }
}

function deliveryMessage(answer) {
  if (answer.code === "reservation_in_progress") return tr("Hay reservas en curso. Consulta las entregas pendientes.",
    "Reservations are in progress. Check the pending deliveries.");
  if (answer.status === "done") return tr("Entrega confirmada.", "Delivery confirmed.");
  if (answer.status === "pending") return tr("Entrega pendiente. Vuelve a pulsar la acción para consultar el resultado.",
    "Delivery pending. Select the action again to check the result.");
  if (answer.code === "no_uncovered_parts") return tr("No quedan cantidades nuevas por enviar. Consulta la cobertura para ver los envíos por confirmar.",
    "There are no new quantities to send. Check purchase coverage for unconfirmed shipments.");
  if (answer.code === "no_missing_parts") return tr("La reserva cubre todas las piezas.", "The reservation covers every part.");
  return tr("No se pudo completar la entrega. Puedes reintentar.", "Could not complete the delivery. You can retry.");
}

async function sendLotAction(lot, path, fields, button, reserve) {
  const controls = reserve ? [button, ...$("lot-reserve").querySelectorAll("button")] : [button];
  controls.forEach(control => { control.disabled = true; });
  deliveryState.textContent = tr("Enviando el lote…", "Sending the lot…");
  try {
    const answer = await api(lotEndpoint(lot) + path, fields);
    if (lot !== visibleLot) return;
    await refreshLotDeliveries(lot, reserve && answer.status === "done");
    if (lot === visibleLot) {
      deliveryState.textContent = deliveryMessage(answer);
      if (fields.only_uncovered) void refreshPurchaseReceipts();
    }
  } catch {
    if (lot === visibleLot) deliveryState.textContent = deliveryMessage({ status: "failed" });
  } finally {
    controls.forEach(control => { control.disabled = false; });
  }
}

for (const [operation, form] of [["reserve", $("lot-reserve")], ["purchases", $("lot-purchases")]]) {
  form.onsubmit = event => {
    event.preventDefault();
    const fields = Object.fromEntries(new FormData(form));
    const button = event.submitter || form.querySelector("button");
    if (button.id === "lot-buy-uncovered") fields.only_uncovered = true;
    if (button.id === "lot-reserve-missing") fields.only_missing = true;
    if (operation === "reserve" && fields.uri.includes("#")) {
      const divider = fields.uri.indexOf("#");
      const fragment = fields.uri.slice(divider + 1);
      try {
        fields.locator = decodeURIComponent(fragment);
      } catch {
        fields.locator = fragment;
      }
      fields.uri = fields.uri.slice(0, divider);
    }
    void sendLotAction(visibleLot, operation, fields, button, operation === "reserve");
  };
}


const sharedPanel = $("lot-shared");
const sharedForm = $("lot-shared-form");
const sharedStatus = $("lot-shared-status");
const sharedSubmit = sharedForm.querySelector("button[type=submit]");
const otherLot = sharedForm.elements.other_id;
const extraLots = $("lot-shared-extra");
const addSharedLot = $("lot-shared-add");
const sharedPreview = $("lot-shared-preview");
let workshopChoices = [];

function previewWorkshopChoice(select = otherLot) {
  const choice = workshopChoices.find(item => item.id === select.value);
  sharedPreview.hidden = !choice;
  if (!choice) return;
  const text = [choice.name, tr("Unidades: ", "Units: ") + choice.quantity, tr("Pedidos: ", "Orders: ") + choice.jobs];
  if (choice.requested_by) text.push(tr("Día solicitado: ", "Requested day: ") + choice.requested_by);
  text.push(choice.without_duration
    ? tr("Sin duración: ", "Missing duration: ") + choice.without_duration
    : tr("Duraciones completas", "All durations entered"));
  $("lot-shared-preview-text").textContent = text.join(", ");
  $("lot-shared-preview-open").href = "#/record/" + encodeURIComponent(choice.id);
}

function syncWorkshopSelection() {
  const selects = [...sharedForm.querySelectorAll("select")];
  const selected = new Set(selects.map(select => select.value).filter(Boolean));
  for (const select of selects) {
    for (const option of select.options) {
      option.disabled = option.value !== select.value && selected.has(option.value);
    }
  }
  addSharedLot.disabled = selects.length >= workshopChoices.length;
}

function populateWorkshopSelect(select) {
  const previous = select.value;
  const label = item => [item.name, item.requested_by].filter(Boolean).join(", ");
  const counts = new Map();
  for (const item of workshopChoices) counts.set(label(item), (counts.get(label(item)) || 0) + 1);
  const placeholder = select === otherLot ? [] : [new Option(tr("Elegir lote", "Choose lot"), "")];
  select.replaceChildren(...placeholder, ...workshopChoices.map(item => {
    const title = label(item);
    return new Option(counts.get(title) > 1 ? title + ", " + item.id.slice(0, 8) : title, item.id);
  }));
  if (workshopChoices.some(item => item.id === previous)) select.value = previous;
  select.disabled = workshopChoices.length === 0;
}

function bindWorkshopSelect(select) {
  select.onchange = () => {
    syncWorkshopSelection();
    previewWorkshopChoice(select);
  };
  select.onfocus = () => previewWorkshopChoice(select);
}

bindWorkshopSelect(otherLot);

addSharedLot.onclick = () => {
  const row = node("div", undefined, "actions");
  const label = node("label", tr("Lote adicional", "Additional lot"));
  const select = node("select");
  select.required = true;
  populateWorkshopSelect(select);
  bindWorkshopSelect(select);
  label.append(select);
  const remove = node("button", tr("Quitar lote", "Remove lot"));
  remove.type = "button";
  remove.onclick = () => {
    row.remove();
    syncWorkshopSelection();
    if (addSharedLot.disabled) otherLot.focus();
    else addSharedLot.focus();
    previewWorkshopChoice();
  };
  row.append(label, remove);
  extraLots.append(row);
  syncWorkshopSelection();
  select.focus();
};

sharedPanel.ontoggle = async () => {
  if (!sharedPanel.open) return;
  const lot = visibleLot;
  sharedPreview.hidden = true;
  sharedSubmit.disabled = addSharedLot.disabled = true;
  for (const select of sharedForm.querySelectorAll("select")) select.disabled = true;
  sharedStatus.textContent = tr("Buscando lotes guardados…", "Finding saved lots…");
  try {
    const choices = await api(lotEndpoint(lot) + "shared-candidates");
    if (lot !== visibleLot) return;
    workshopChoices = choices.sort((a, b) => a.name.localeCompare(b.name, lang));
    for (const select of sharedForm.querySelectorAll("select")) populateWorkshopSelect(select);
    syncWorkshopSelection();
    previewWorkshopChoice();
    sharedSubmit.disabled = choices.length === 0;
    sharedStatus.textContent = choices.length ? "" : tr("Guarda otro lote para compartir los recursos.",
      "Save another lot to share the resources.");
  } catch {
    if (lot === visibleLot) sharedStatus.textContent = tr("No se pudieron leer los lotes. Vuelve a abrir la sección.",
      "Could not read the lots. Reopen this section.");
  }
};

sharedForm.onsubmit = async event => {
  event.preventDefault();
  const version = epoch;
  sharedSubmit.disabled = true;
  const refreshMaterials = sharedForm.elements.refresh_materials.checked;
  sharedStatus.textContent = refreshMaterials ? tr("Consultando recepciones y calculando…", "Checking receipts and scheduling…")
    : tr("Calculando los lotes…", "Scheduling the lots…");
  try {
    const saved = await api(lotEndpoint(visibleLot) + "shared-workshop",
      { other_ids: [...sharedForm.querySelectorAll("select")].map(select => select.value),
        seconds: Number($("seconds").value),
        planning_start: sharedForm.elements.planning_start.value || null, refresh_materials: refreshMaterials });
    if (version === epoch) await openRecord(saved.id);
    await history();
  } catch (error) {
    if (version === epoch) sharedStatus.textContent = error.status === 422 && lang === "en"
      ? "Choose at least two different lots with saved job durations and compatible time units."
      : error.message;
  } finally {
    if (version === epoch) sharedSubmit.disabled = false;
  }
};

function renderLot(review) {
  const lot = problem?.lot;
  $("lot-panel").hidden = !lot;
  $("save-lot-draft").hidden = !lotRecordId(lot);
  if (visibleLot === lot) return;
  if (lotRecordId(visibleLot) !== lotRecordId(lot) || !lotRecordId(lot)) $("lot-shortages-only").checked = false;
  if (lotRecordId(visibleLot) !== lotRecordId(lot) || !lot) {
    lotJobPanel.open = false;
    $("lot-job-readiness-status").textContent = "";
    $("lot-job-readiness-list").replaceChildren();
  }
  visibleLot = lot;
  sharedPanel.open = false;
  sharedPanel.hidden = true;
  workshopChoices = [];
  otherLot.replaceChildren();
  extraLots.replaceChildren();
  addSharedLot.disabled = true;
  previewWorkshopChoice();
  sharedForm.elements.planning_start.value = review?.planning_start || "";
  sharedForm.elements.refresh_materials.checked = false;
  sharedStatus.textContent = "";
  repeatLotPanel.open = false;
  repeatLotPanel.hidden = !lotRecordId(lot);
  if (!lot) {
    refreshLotJobReadiness();
    return;
  }
  repeatLotForm.elements.name.value = problem.name;
  repeatLotForm.elements.quantity.value = lot.quantity;
  repeatLotForm.elements.requested_by.value = lot.requested_by || "";
  $("lot-repeat-status").textContent = "";
  $("lot-summary").textContent = tr("Unidades del lote: ", "Batch quantity: ") + lot.quantity +
    (lot.requested_by ? tr(", fecha solicitada: ", ", requested date: ") + lot.requested_by : "");
  const origin = $("lot-origin");
  origin.replaceChildren();
  origin.hidden = !lot.origin;
  if (lot.origin) {
    const title = lot.origin.uri.startsWith("hoard://dantzig/plan/")
      ? tr("Abrir lote anterior", "Open previous lot") : tr("Abrir origen del lote", "Open lot source");
    origin.append(referenceLink(lot.origin, title), ", " + tr("Revisión ", "Revision ") + lot.origin.revision);
  }
  const available = review?.available || Object.fromEntries((review?.shortages || [])
    .map(line => [line.line_id, line.available]));
  $("lot-only-available").checked = Boolean(review?.only_available);
  $("lot-planning-start").value = review?.planning_start || "";
  $("lot-available-at").value = review?.available_at ?? 0;
  restoreLotClosures(review?.variant_closures || []);
  $("lot-variant-closures").open = Boolean(review?.variant_closures?.length);
  const number = new Intl.NumberFormat(lang);
  const addressStatus = $("lot-line-address-status");
  addressStatus.textContent = "";
  $("lot-quantities").replaceChildren(...lot.parts.map(part => {
    const required = part.quantity * lot.quantity;
    const label = node("label", tr("Disponible para ", "Available for ") + partName(part) + " (" + number.format(required) + " " + part.unit + ")");
    const input = node("input");
    input.type = "number";
    input.min = "0";
    input.step = "any";
    input.required = true;
    input.value = available[part.line_id] ?? required;
    input.dataset.line = part.line_id;
    label.append(input);
    const line = node("div", undefined, "lot-material-line");
    line.dataset.required = required;
    const source = referenceLink(part.part_ref, tr("Abrir pieza ", "Open part ") + part.line_id);
    const timing = node("label", tr("Llegada del resto", "Remaining material arrives"));
    const arrival = node("input");
    arrival.type = "number";
    arrival.min = "0";
    arrival.step = "1";
    arrival.placeholder = tr("Por defecto", "Default");
    arrival.value = review?.arrival_by_line?.[part.line_id] ?? "";
    arrival.dataset.arrival = part.line_id;
    timing.append(arrival);
    const actions = node("div", undefined, "actions");
    actions.append(source);
    if (lot.plan?.uri) {
      const title = tr("Copiar dirección del material", "Copy material address");
      const copy = node("button", title);
      copy.type = "button";
      copy.setAttribute("aria-label", title + ", " + part.line_id);
      copy.onclick = async () => {
        const uri = refHref({ uri: lot.plan.uri, locator: "material:" + part.line_id });
        try {
          await navigator.clipboard.writeText(uri);
          if (lot === visibleLot) addressStatus.textContent = tr("Dirección copiada. ", "Address copied. ") + part.line_id;
        } catch {
          if (lot === visibleLot) addressStatus.textContent = uri;
        }
      };
      actions.append(copy);
    }
    line.append(label, timing, actions);
    return line;
  }));
  syncLotArrivalFields();
  updateLotReadiness();
  refreshLotJobReadiness();
  $("lot-state").textContent = "";
  $("lot-receipt-status").textContent = "";
  $("lot-receipt-lines").replaceChildren();
  coverageStatus.textContent = "";
  coverageList.replaceChildren();
  receiptRefresh.hidden = true;
  lotDeliveries.hidden = !lot.plan || !lot.project;
  deliveryLinks.replaceChildren();
  deliveryState.textContent = "";
  $("lot-reserve").reset();
  $("lot-purchases").reset();
  locationSearchRevision++;
  inventorySearch.reset();
  inventorySearch.querySelector("button").disabled = false;
  inventoryOptions.replaceChildren();
  inventoryStatus.textContent = "";
  if (!lotDeliveries.hidden) {
    void refreshLotDeliveries(lot, !review, true).catch(() => {
      if (lot === visibleLot) deliveryState.textContent = tr("No se pudieron leer las entregas del lote.",
        "Could not read the lot's deliveries.");
    });
  }
}

repeatLotForm.onsubmit = async event => {
  event.preventDefault();
  const version = epoch;
  const button = repeatLotForm.querySelector("button");
  const status = $("lot-repeat-status");
  const fields = repeatLotForm.elements;
  button.disabled = true;
  status.textContent = tr("Creando el lote…", "Creating the lot…");
  try {
    const saved = await api(lotEndpoint(visibleLot) + "repeat", {
      name: fields.name.value, quantity: fields.quantity.valueAsNumber, requested_by: fields.requested_by.value || null,
    });
    if (version === epoch) await openRecord(saved.id);
    await history();
  } catch (error) {
    if (version === epoch) status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
};

lotCompare.onsubmit = async event => {
  event.preventDefault();
  if (!formValid()) return;
  const version = epoch;
  const button = lotCompare.querySelector("button[type=submit]");
  const state = $("lot-state");
  button.disabled = true;
  state.textContent = tr("Calculando los dos escenarios…", "Calculating both scenarios…");
  try {
    const comparison = await api("/api/lots/compare", { problem, ...lotInputs(), seconds: Number($("seconds").value) });
    if (version !== epoch) return;
    if (comparison.status === "blocked") {
      state.textContent = tr("Ningún pedido se puede planificar con el material disponible.",
        "No orders can be scheduled with the available materials.");
      lotJobPanel.open = true;
      return;
    }
    await openRecord(comparison.id);
    await history();
  } catch (error) {
    if (version === epoch) state.textContent = error.message;
  } finally {
    button.disabled = false;
  }
};

function jobMaterials(job, parts) {
  const panel = node("details", undefined, "job-materials");
  const title = node("summary");
  const selected = new Set([job.material_line, ...(job.material_lines || [])].filter(Boolean));
  const updateTitle = () => {
    title.textContent = tr("Piezas", "Parts") + " (" + selected.size + ")";
    title.setAttribute("aria-label", tr("Piezas requeridas para ", "Parts required for ") + job.id + " (" + selected.size + ")");
  };
  const saveSelection = () => {
    job.material_line = null;
    job.material_lines = [...selected];
    updateTitle();
    changed();
  };
  panel.append(title);
  updateTitle();
  const choices = [];
  if (parts.length > 1) {
    const actions = node("div", undefined, "job-material-actions");
    for (const [checked, text] of [[true, tr("Marcar todas", "Select all")], [false, tr("Quitar todas", "Clear all")]]) {
      const button = node("button", text);
      button.type = "button";
      button.onclick = () => {
        selected.clear();
        for (const [line, box] of choices) {
          box.checked = checked;
          if (checked) selected.add(line);
        }
        saveSelection();
      };
      actions.append(button);
    }
    panel.append(actions);
  }
  for (const part of parts) {
    const label = node("label");
    const box = node("input");
    box.type = "checkbox";
    box.checked = selected.has(part.line_id);
    box.onchange = () => {
      if (box.checked) selected.add(part.line_id);
      else selected.delete(part.line_id);
      saveSelection();
    };
    choices.push([part.line_id, box]);
    label.append(box, node("span", part.line_id));
    panel.append(label);
  }
  return panel;
}

function render(lotReview = null) {
  renderLot(lotReview);
  problem.unavailability ??= {};
  problem.recurring_unavailability ??= {};
  $("name").value = problem.name;
  $("unit").value = problem.unit;
  $("change").value = problem.family_change;
  $("horizon").value = problem.horizon ?? "";
  $("objective").value = problem.objective;
  const source = $("project-source");
  const addresses = [problem.source_uri, ...(problem.additional_sources || [])].filter(Boolean);
  source.hidden = !addresses.length;
  source.replaceChildren();
  addresses.forEach((address, index) => {
    if (index) source.append(", ");
    if (address.startsWith("hoard://")) {
      const file = tr("Archivo de origen", "Source file");
      const sourceLabel = address.startsWith("hoard://dantzig/configuration/")
        ? tr("Configuración de origen", "Source configuration")
        : address.startsWith("hoard://atlas/file/")
          ? file
          : address.startsWith("hoard://dantzig/plan/")
            ? tr("Lote de origen", "Source lot")
            : tr("Proyecto de origen", "Source project");
      const link = node("a", sourceLabel + (index ? " " + (index + 1) : ""));
      link.href = address;
      source.append(link);
    } else source.append(address);
  });
  $("resources").replaceChildren();
  for (const resource of problem.resources) {
    const group = node("div", undefined, "resource");
    const input = node("input");
    input.value = resource;
    input.setAttribute("aria-label", tr("Nombre del recurso", "Resource name"));
    group.append(input);
    input.addEventListener("change", () => {
      const next = input.value.trim();
      if (!next || (problem.resources.includes(next) && next !== resource)) {
        input.value = resource;
        message(tr("Cada recurso necesita un nombre distinto y no vacío.", "Each resource needs a unique, non-empty name."), true);
        return;
      }
      if (next === resource) return;
      problem.resources = problem.resources.map((r) =>
        r === resource ? next : r,
      );
      for (const j of problem.jobs) {
        if (j.fixed_resource === resource) j.fixed_resource = next;
        if (Object.hasOwn(j.durations, resource)) {
          setDuration(j, next, j.durations[resource]);
          delete j.durations[resource];
        }
      }
      moveResource(resource, next);
      restoreLotClosures(lotClosures().map(closure =>
        closure.resource === resource ? { ...closure, resource: next } : closure));
      for (const map of [problem.unavailability, problem.recurring_unavailability]) {
        if (Object.hasOwn(map, resource)) {
          setWindows(next, map[resource], map);
          delete map[resource];
        }
      }
      changed();
      render();
    });
    const remove = node("button", tr("Retirar", "Remove"));
    remove.type = "button";
    remove.setAttribute("aria-label", tr(`Retirar recurso ${resource}`, `Remove resource ${resource}`));
    remove.disabled = problem.resources.length === 1;
    remove.onclick = () => {
      problem.resources = problem.resources.filter((r) => r !== resource);
      for (const j of problem.jobs) {
        delete j.durations[resource];
        if (j.fixed_resource === resource) j.fixed_resource = null;
      }
      delete problem.unavailability[resource];
      delete problem.recurring_unavailability[resource];
      moveResource(resource, null);
      restoreLotClosures(lotClosures().filter(closure => closure.resource !== resource));
      changed();
      render();
    };
    group.append(remove);
    const calendar = node("details", undefined, "resource-calendar");
    const periods = windows(problem.unavailability, resource);
    const series = windows(problem.recurring_unavailability, resource);
    const total = periods.length + series.length;
    calendar.open = total > 0;
    calendar.append(node("summary", tr(`Sin disponibilidad (${total})`, `Unavailable (${total})`)));
    const table = node("table");
    const thead = node("thead");
    const headings = node("tr");
    for (const title of [tr("Inicio", "Start"), tr("Fin", "End"), tr("Acciones", "Actions")]) headings.append(node("th", title));
    thead.append(headings);
    table.append(thead);
    const tbody = node("tbody");
    periods.forEach((period, index) => {
      const row = node("tr");
      for (const field of ["start", "end"]) {
        const input = cellInput(row, period[field],
          `${field === "start" ? tr("Inicio", "Start") : tr("Fin", "End")} del periodo ${index + 1} en ${resource}`,
          "number", (v) => (period[field] = number(v)));
        input.required = true;
        if (field === "end") input.min = "1";
      }
      const td = node("td");
      const drop = node("button", tr("Retirar", "Remove"));
      drop.type = "button";
      drop.setAttribute("aria-label", tr(`Retirar periodo ${index + 1} en ${resource}`, `Remove period ${index + 1} on ${resource}`));
      drop.onclick = () => {
        periods.splice(index, 1);
        changed();
        render();
      };
      td.append(drop);
      row.append(td);
      tbody.append(row);
    });
    table.append(tbody);
    const add = node("button", tr("Añadir periodo", "Add period"));
    add.type = "button";
    add.setAttribute("aria-label", tr(`Añadir periodo sin disponibilidad en ${resource}`, `Add unavailable period on ${resource}`));
    add.onclick = () => {
      setWindows(resource, [...periods, { start: 0, end: 1 }]);
      changed();
      render();
    };
    calendar.append(table, recurringControls(resource, series), add);
    group.append(calendar);
    $("resources").append(group);
  }
  const head = node("tr");
  for (const title of [
    tr("Pedido", "Job"),
    tr("Familia", "Family"),
    ...problem.resources.map((r) => tr(`Duración en ${r}`, `Duration on ${r}`)),
    tr("Disponible desde", "Available from"),
    tr("Entrega deseada", "Due time"),
    tr("Límite obligatorio", "Hard deadline"),
    tr("Peso del retraso", "Lateness weight"),
    tr("Recurso fijado", "Fixed resource"),
    tr("Inicio fijado", "Fixed start"),
    tr("Después de", "After"),
    ...(problem.lot?.parts.length ? [tr("Materiales", "Materials")] : []),
    tr("Acciones", "Actions"),
  ]) {
    const th = node("th", title);
    th.scope = "col";
    head.append(th);
  }
  for (const field of $("resources").querySelectorAll("input, select")) field.setAttribute("form", "planner");
  $("jobs").querySelector("thead").replaceChildren(head);
  const body = $("jobs").querySelector("tbody");
  body.replaceChildren();
  problem.jobs.forEach((j, index) => {
    const row = node("tr");
    cellInput(
      row,
      j.id,
      tr(`Identificador pedido ${index + 1}`, `Job ${index + 1} ID`),
      "text",
      (v) => {
        j.id = v;
        jobSelector.options[index].text = jobChoice(j, index);
        if (duplicatePanel.open) duplicateSelection.children[index].lastChild.textContent = jobChoice(j, index);
      },
    ).required = true;
    cellInput(
      row,
      j.family,
      tr(`Familia pedido ${index + 1}`, `Job ${index + 1} family`),
      "text",
      (v) => (j.family = v),
    );
    const fixedResource = node("select");
    const resourceLabel = tr("Recurso fijado", "Fixed resource");
    fixedResource.setAttribute("aria-label", resourceLabel + " \u00b7 " + (index + 1));
    function availableResources() {
      fixedResource.replaceChildren(
        new Option(tr("Cualquiera compatible", "Any compatible resource"), ""),
        ...problem.resources.filter(resource => Object.hasOwn(j.durations, resource))
          .map(resource => new Option(resource, resource)),
      );
      fixedResource.value = j.fixed_resource ?? "";
    }
    bind(fixedResource, value => { j.fixed_resource = value || null; });
    availableResources();
    for (const r of problem.resources) {
      const input = cellInput(
        row,
        j.durations[r],
        tr(`Duración pedido ${index + 1} en ${r}`, `Job ${index + 1} duration on ${r}`),
        "number",
        (v) => {
          if (v === "") {
            delete j.durations[r];
            if (j.fixed_resource === r) j.fixed_resource = null;
          } else {
            setDuration(j, r, number(v));
          }
          availableResources();
        },
      );
      input.min = "1";
    }
    for (const [field, title] of [
      ["release", tr("Disponibilidad", "Availability")],
      ["due", tr("Entrega deseada", "Due time")],
      ["deadline", tr("Límite obligatorio", "Hard deadline")],
      ["weight", tr("Peso", "Weight")],
    ]) {
      const input = cellInput(
        row,
        j[field],
        tr(`${title} pedido ${index + 1}`, `Job ${index + 1}, ${title}`),
        "number",
        (v) => (j[field] = number(v)),
      );
      if (field === "weight") {
        input.min = "1";
        input.required = true;
      }
      if (field === "release") input.required = true;
    }
    row.appendChild(node("td")).append(fixedResource);
    cellInput(
      row, j.fixed_start, tr("Inicio fijado", "Fixed start") + " \u00b7 " + (index + 1),
      "number", value => { j.fixed_start = number(value); },
    );
    cellInput(
      row,
      j.after.join(", "),
      tr(`Precedencias pedido ${index + 1}`, `Job ${index + 1} predecessors`),
      "text",
      (v) =>
        (j.after = v
          .split(",")
          .map((x) => x.trim())
          .filter(Boolean)),
    ).className = "after";
    if (problem.lot?.parts.length) row.appendChild(node("td", undefined, "job-materials-cell")).append(jobMaterials(j, problem.lot.parts));
    const td = node("td");
    const remove = node("button", tr("Retirar", "Remove"));
    remove.type = "button";
    remove.setAttribute("aria-label", tr(`Retirar pedido ${index + 1}`, `Remove job ${index + 1}`));
    remove.onclick = () => {
      problem.jobs.splice(index, 1);
      changed();
      render();
    };
    td.append(remove);
    row.append(td);
    const places = ["", "family", ...problem.resources.map(name => "durations/" + encodeURIComponent(name)), "release", "due", "deadline", "weight", "fixed_resource", "fixed_start", "after"];
    places.forEach((place, at) => {
      const field = row.cells[at].firstElementChild;
      if (field) field.dataset.proposalPath = "jobs/" + encodeURIComponent(j.id) + (place ? "/" + place : "");
    });
    for (const cell of row.cells) cell.dataset.caption = head.cells[cell.cellIndex].textContent;
    body.append(row);
  });
  const selected = jobSelector.selectedIndex;
  jobSelector.replaceChildren(...problem.jobs.map((job, index) => new Option(jobChoice(job, index))));
  showJobCard(selected);
  renderDuplicateList();
}
function install(value, { keepAddress = false, lotReview = null } = {}) {
  problem = structuredClone(value);
  epoch++;
  runs = [];
  $("results").hidden = true;
  setRecord(null, !keepAddress);
  render(lotReview);
  show("edit");
  stash();
}
function formValid() {
  show("edit");
  for (const input of [...$("planner").elements].filter(field => field.type === "number")) {
    const exact =
      input.id === "seconds" ||
      input.value === "" ||
      Number.isSafeInteger(Number(input.value));
    input.setCustomValidity(
      exact
        ? ""
        : tr("Este entero no se puede representar sin perder cifras en el editor. Importa el documento desde una herramienta MCP o utiliza otra unidad de tiempo.", "This integer is too large for the editor to represent exactly. Use an MCP tool or a different time unit."),
    );
  }
  const wrong = [...$("planner").elements].find(field => !field.checkValidity());
  if (wrong) moveTo(wrong);
  if (!$("planner").reportValidity()) return false;
  if (!problem.jobs.length) {
    message(tr("Añade al menos un pedido.", "Add at least one job."), true);
    return false;
  }
  return true;
}
function setBusy(value) {
  busy = value;
  for (const id of ["compare", "save", "example", "import"])
    $(id).disabled = value;
  $("solve").disabled = value;
  $("save-as").disabled = value;
}
function shortcutTo(label, action, title) {
  const shortcut = node("button", label, "quiet");
  shortcut.type = "button";
  if (title) shortcut.setAttribute("aria-label", title);
  shortcut.onclick = action;
  return shortcut;
}
function drawCapacity(result, showSequence) {
  const panel = node("div", undefined, "plan-capacity");
  panel.append(node("h4", tr("Carga por recurso", "Resource load")));
  const capacity = node("ul", undefined, "resource-usage");
  const percent = new Intl.NumberFormat(lang, { style: "percent", maximumFractionDigits: 0 });
  for (const entry of result.summary.resources) {
    const item = node("li");
    const used = entry.available ? entry.work / entry.available : 0;
    const amount = node("span", entry.available ? percent.format(used) : tr("Cerrado", "Closed"));
    amount.title = entry.available ? span(entry.work, result.unit) + tr(" de ", " of ") + span(entry.available, result.unit) : "";
    const meter = node("div", undefined, "h-prog h-neutro");
    meter.style.setProperty("--v", Math.min(1, used));
    item.append(shortcutTo(entry.resource, () => showSequence({ name: entry.resource }), tr("Ver pedidos de ", "Show jobs on ") + entry.resource), amount, meter);
    capacity.append(item);
  }
  panel.append(capacity);
  return panel;
}
function figures(rows) {
  const list = node("dl", undefined, "figures");
  for (const [label, value] of rows.filter(Boolean)) {
    const data = node("dd");
    data.append(value);
    list.append(node("dt", label), data);
  }
  return list;
}
function sequenceFilters(resources, rows, table) {
  const panel = node("div", undefined, "sequence-filters");
  const queryLabel = node("label", tr("Buscar pedido", "Find a job"), "sequence-query");
  const query = node("input");
  query.type = "search";
  queryLabel.append(query);
  const clear = node("button", tr("Quitar filtros", "Clear filters"));
  clear.type = "button";
  clear.hidden = true;
  const resourceLabel = node("label", tr("Recurso", "Resource"));
  const resource = node("select");
  resource.append(new Option(tr("Todos los recursos", "All resources"), ""),
    ...resources.map(name => new Option(name, name)));
  resourceLabel.append(resource);
  const lateLabel = node("label", undefined, "sequence-late");
  const late = node("input");
  late.type = "checkbox";
  lateLabel.append(late, node("span", tr("Solo con retraso", "Late jobs only")));
  const state = node("p", undefined, "help");
  state.setAttribute("role", "status");
  const includes = (row, term) => searchText(row.job).includes(term);
  function filter() {
    const term = searchText(query.value.trim());
    let count = 0;
    for (const row of rows) {
      row.element.hidden = !includes(row, term) || Boolean(resource.value && row.resource !== resource.value) ||
        (late.checked && !row.late);
      if (!row.element.hidden) count++;
    }
    table.hidden = count === 0;
    clear.hidden = !query.value.trim() && !resource.value && !late.checked;
    state.textContent = count
      ? tr(count + " de " + rows.length + " pedidos.", count + " of " + rows.length + " jobs.")
      : tr("No hay pedidos con estos filtros.", "No jobs match these filters.");
  }
  resource.onchange = late.onchange = filter;
  query.oninput = filter;
  clear.onclick = () => {
    query.value = resource.value = "";
    late.checked = false;
    filter();
    query.focus();
  };
  panel.append(queryLabel, resourceLabel, lateLabel, clear, state);
  function show({ name = "", lateOnly = false }) {
    query.value = "";
    resource.value = name;
    late.checked = lateOnly;
    filter();
    moveTo(lateOnly ? late : resource);
  }
  function reveal(row) {
    if (row.element.hidden) {
      if (!includes(row, searchText(query.value.trim()))) query.value = "";
      if (resource.value && resource.value !== row.resource) resource.value = row.resource;
      if (late.checked && !row.late) late.checked = false;
      filter();
    }
    moveTo(row.element);
  }
  return { panel, show, reveal };
}

function replanControls(run) {
  const panel = node("details", undefined, "replan-controls");
  panel.append(node("summary", tr("Replanificar desde un corte", "Reschedule from a cutoff")));
  const form = node("form", undefined, "actions");
  const label = node("label", tr("Corte", "Cutoff") + " (" + run.problem.unit + ")");
  const cutoff = node("input");
  cutoff.type = "number";
  cutoff.min = "0";
  cutoff.step = "1";
  cutoff.required = true;
  label.append(cutoff);
  const submit = node("button", tr("Preparar variante", "Prepare variant"));
  submit.type = "submit";
  const status = node("p", undefined, "help");
  status.setAttribute("role", "status");
  form.append(label, submit);
  panel.append(node("p", tr("Fija los pedidos iniciados antes del corte. Los pendientes quedan disponibles desde ese instante.",
    "Keep jobs started before the cutoff fixed. Pending jobs become available at the cutoff."), "help"), form, status);
  form.onsubmit = async event => {
    event.preventDefault();
    const version = epoch;
    submit.disabled = true;
    status.textContent = tr("Preparando borrador…", "Preparing draft…");
    try {
      const prepared = await api("/api/records/" + encodeURIComponent(run.id) + "/replan?cutoff=" + encodeURIComponent(cutoff.value));
      if (epoch !== version) return;
      comparisonBase = run;
      install(prepared.draft);
      message(tr("Pedidos fijados: ", "Jobs fixed: ") + prepared.fixed_jobs + ". " +
        tr("Puedes cambiar el calendario y calcular la variante.", "Edit the calendar and run the variant."));
      moveTo($("jobs-heading"));
    } catch (error) {
      status.textContent = error.message;
    } finally {
      submit.disabled = false;
    }
  };
  return panel;
}

function deadlineVariantAction(run) {
  const panel = node("div", undefined, "deadline-review");
  const button = node("button", tr("Calcular con plazos flexibles", "Calculate with flexible deadlines"));
  button.type = "button";
  const status = node("p", undefined, "help");
  status.setAttribute("role", "status");
  const note = node("p", tr("Trata los límites obligatorios como fechas deseadas y prioriza las entregas.",
    "Treat hard deadlines as due times and prioritize deliveries."), "help");
  button.onclick = async () => {
    const version = epoch;
    button.disabled = true;
    status.textContent = tr("Calculando variante…", "Calculating variant…");
    try {
      const query = new URLSearchParams({ name: run.name + tr(", plazos flexibles", ", flexible deadlines") });
      const variant = await api("/api/records/" + encodeURIComponent(run.id) + "/deadline-variant?" + query, {});
      if (epoch === version && panel.isConnected) await openRecord(variant.id);
      await history();
    } catch (error) {
      status.textContent = tr("No se pudo calcular la variante. Vuelve a intentarlo.",
        "Could not calculate the variant. Try again.");
    } finally {
      button.disabled = false;
    }
  };
  panel.append(note, button, status);
  return panel;
}

function deadlineReview(run) {
  const panel = node("div", undefined, "deadline-review");
  panel.append(node("h4", tr("Límites originales", "Original deadlines")));
  const original = node("a", tr("Abrir cálculo original", "Open original run"));
  original.href = "#/record/" + run.deadline_review.original_uri.split("/").at(-1);
  panel.append(original);
  const items = run.deadline_review.exceeded;
  if (items.length) {
    const list = node("ul");
    for (const { job, deadline, end, delay } of items) {
      list.append(node("li", job + tr(": límite " + deadline + ", termina en " + end,
        ": deadline " + deadline + ", finishes at " + end) + " (+" + delay + " " + run.problem.unit + ")"));
    }
    panel.append(list);
  }
  return panel;
}

function sharedWorkshopSummary(run) {
  const panel = node("section", undefined, "shared-workshop");
  const { lots, jobs, planning_start, unit_seconds, comparison } = run.shared_workshop;
  const finishTimes = new Map(lots.map(lot => [lot.uri, lot.shared_finish]));
  const finishingOrders = new Map();
  for (const assignment of run.result.schedule) {
    const source = jobs[assignment.job];
    if (source && assignment.end === finishTimes.get(source.lot_uri)) {
      if (!finishingOrders.has(source.lot_uri)) finishingOrders.set(source.lot_uri, []);
      finishingOrders.get(source.lot_uri).push(assignment.job);
    }
  }
  panel.append(node("h4", tr("Capacidad compartida", "Shared capacity")));
  const clock = new Intl.DateTimeFormat(lang, { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" });
  const date = new Intl.DateTimeFormat(lang, { dateStyle: "medium", timeZone: "UTC" });
  const localClock = value => clock.format(new Date(value + "Z"));
  if (planning_start) {
    panel.append(node("p", unit_seconds
      ? tr("Comienzo del taller: ", "Workshop start: ") + localClock(planning_start)
      : tr("La unidad de tiempo del plan no permite mostrar fechas.", "This plan’s time unit cannot be converted to dates.")));
  }
  function finishStatus({ finish_at, on_time }) {
    if (!finish_at) return tr("Sin asignar", "Unscheduled");
    const status = on_time === null ? "" : on_time
      ? tr(", en plazo", ", on time")
      : tr(", fuera de plazo", ", late");
    return localClock(finish_at) + status;
  }
  const list = node("ul", undefined, "shared-workshop-lots");
  const unit = run.result.unit;
  const time = value => value == null ? tr("Sin asignar", "Unscheduled") : value + " " + unit;
  if (comparison) {
    const { closure } = comparison;
    const base = node("a", tr("Abrir cálculo base", "Open reference schedule"));
    base.href = "#/record/" + encodeURIComponent(comparison.base_id);
    const description = node("p", closure
      ? tr("Cierre simulado: ", "Simulated closure: ") + closure.resource +
        ", " + closure.start + "–" + closure.end + " " + unit + ", "
      : tr("Cola recalculada desde los lotes. ", "Queue recalculated from source lots. "));
    description.append(base);
    panel.append(description);
    if (comparison.cutoff != null) {
      panel.append(node("p", tr("Corte de trabajo: ", "Work cutoff: ") + time(comparison.cutoff) +
        tr(", pedidos fijados: ", ", fixed orders: ") + comparison.fixed_jobs));
    }
  }
  for (const lot of lots) {
    const row = node("li");
    const link = node("a", lot.name);
    link.href = "#/record/" + lot.uri.split("/").at(-1);
    row.append(link, ", " + tr("Por separado: ", "Separate: ") + time(lot.alone_finish) +
      tr(", en conjunto: ", ", shared: ") + time(lot.shared_finish));
    if (lot.delta != null) {
      row.append(" (" + (lot.delta > 0 ? "+" : "") + lot.delta + " " + unit + ")");
    }
    if (comparison) {
      const delta = lot.reference_delta;
      const change = delta == null ? tr("Sin diferencia medible", "No measurable change") :
        (delta > 0 ? "+" : "") + delta + " " + unit;
      const reference = lot.reference_finish == null ? time(null) : lot.reference_finish + " " + (comparison.reference_unit || unit);
      row.append(node("p", tr("Base: ", "Reference: ") + reference +
        tr(", cambio: ", ", change: ") + change, "shared-workshop-change"));
    }
    if (lot.calendar) {
      const calendar = node("ul", undefined, "shared-workshop-dates");
      if (lot.requested_by) {
        calendar.append(node("li", tr("Día solicitado: ", "Requested day: ") +
          date.format(new Date(lot.requested_by + "T00:00:00Z"))));
      }
      calendar.append(node("li", tr("Por separado: ", "Separate: ") + finishStatus(lot.calendar.alone)),
        node("li", tr("En conjunto: ", "Shared: ") + finishStatus(lot.calendar.shared)));
      row.append(calendar);
    }
    const orders = finishingOrders.get(lot.uri) || [];
    if (orders.length) {
      const links = node("div", undefined, "shared-workshop-finish-links");
      for (const job of orders) {
        const link = node("a", tr("Último pedido", "Finishing order") + ", " + jobs[job].job);
        link.href = "#/record/" + encodeURIComponent(run.id) + "?job=" + encodeURIComponent(job);
        links.append(link);
      }
      row.append(links);
    }
    if (lot.material_update) row.append(sharedWorkshopMaterials(lot.material_update));
    if (lot.shortages.length) {
      const shortages = node("ul");
      for (const part of lot.shortages) {
        const item = node("li");
        item.append(referenceLink(part.part_ref, partName(part)), ", " + tr("Faltan ", "Missing ") +
          part.missing + " " + part.unit + tr(", llegada: ", ", arrival: ") + time(part.available_at));
        shortages.append(item);
      }
      row.append(shortages);
      if (lot.project?.uri) row.append(sharedWorkshopReservation(run, lot), sharedWorkshopPurchases(run, lot));
    }
    list.append(row);
  }
  panel.append(sharedWorkshopFilters(list, lots, comparison), list, sharedWorkshopRefresh(run), sharedWorkshopClosure(run));
  const hasProjects = lots.some(lot => lot.project?.uri.startsWith("hoard://atlas/project/"));
  if (hasProjects) {
    panel.append(sharedWorkshopProjects(run));
    if (run.result.schedule.length) panel.append(sharedWorkshopProjects(run, "tables"));
  }
  if (run.result.schedule.length && lots.every(lot => lot.calendar?.shared.finish_at)) {
    const download = node("a", tr("Descargar agenda conjunta (ICS)", "Download shared schedule (ICS)"));
    download.href = "/api/records/" + encodeURIComponent(run.id) + "/shared-workshop/calendar.ics";
    download.download = "";
    panel.append(download);
    if (hasProjects) panel.append(sharedWorkshopProjects(run, "calendars"));
  }
  return panel;
}

function sharedWorkshopRefresh(run) {
  const panel = node("div", undefined, "shared-workshop-refresh");
  const button = node("button", tr("Recalcular desde los lotes", "Recalculate from source lots"));
  button.type = "button";
  const status = node("p", undefined, "help");
  status.setAttribute("role", "status");
  panel.append(button, status);
  button.onclick = async () => {
    const version = epoch;
    button.disabled = true;
    status.textContent = tr("Consultando entregas y recalculando…", "Checking deliveries and recalculating…");
    try {
      const path = "/api/records/" + encodeURIComponent(run.id) + "/shared-workshop/recalculate";
      const refreshed = await api(path + "?seconds=" + encodeURIComponent($("seconds").value), {});
      if (epoch === version && panel.isConnected) await openRecord(refreshed.id);
      await history();
    } catch (error) {
      status.textContent = error.status === 422
        ? tr("Revisa las preparaciones guardadas de los lotes.", "Check the saved lot preparations.")
        : tr("No se pudo recalcular la cola. Puedes reintentar.", "Could not recalculate the queue. You can retry.");
    } finally {
      button.disabled = false;
    }
  };
  return panel;
}

function sharedWorkshopFilters(list, lots, comparison) {
  const panel = node("div", undefined, "actions shared-workshop-filters");
  const label = node("label", tr("Mostrar lotes", "Show lots"));
  const filter = node("select");
  const searchLabel = node("label", tr("Buscar lote", "Find lot"));
  const search = node("input");
  search.type = "search";
  searchLabel.append(search);
  const filters = [
    ["all", tr("Todos", "All"), () => true],
    ["shortage", tr("Con faltas de material", "With material shortages"), lot => lot.shortages.length > 0],
  ];
  if (lots.some(lot => lot.requested_by && lot.calendar)) {
    filters.push(["late", tr("Fuera de plazo", "Late"), lot => lot.calendar?.shared.on_time === false]);
  }
  if (comparison) {
    filters.push(["delayed", tr("Retrasados frente a la base", "Delayed from reference"), lot => lot.reference_delta > 0]);
  }
  const status = node("p", undefined, "help");
  status.setAttribute("role", "status");
  filter.append(...filters.map(([value, name]) => new Option(name, value)));
  function update() {
    const [, , matches] = filters.find(([value]) => value === filter.value);
    const terms = searchText(search.value).trim().split(/\s+/).filter(Boolean);
    let count = 0;
    for (const [index, lot] of lots.entries()) {
      const title = searchText(lot.name);
      const shown = matches(lot) && terms.every(term => title.includes(term));
      list.children[index].hidden = !shown;
      count += Number(shown);
    }
    status.textContent = count
      ? tr(count + " de " + lots.length + " lotes", count + " of " + lots.length + " lots")
      : tr("Ningún lote coincide con la búsqueda y el filtro.", "No lots match the search and filter.");
  }
  filter.onchange = search.oninput = update;
  update();
  label.append(filter);
  panel.append(searchLabel, label, status);
  return panel;
}

function sharedWorkshopLotPath(run, lot) {
  const lotId = lot.uri.split("/").at(-1);
  return "/api/records/" + encodeURIComponent(run.id) + "/shared-workshop/lots/" + encodeURIComponent(lotId);
}

function sharedWorkshopReservation(run, lot) {
  const panel = node("details", undefined, "shared-workshop-reservation");
  panel.append(node("summary", tr("Completar reserva de inventario", "Complete inventory reservation")));
  const form = node("form", undefined, "actions");
  const label = node("label", tr("Ubicación", "Location"));
  const query = node("input");
  query.type = "search";
  query.required = true;
  label.append(query);
  const search = node("button", tr("Buscar ubicación", "Find location"));
  search.type = "submit";
  const places = node("ul");
  const status = node("p", undefined, "help");
  status.setAttribute("role", "status");
  const amounts = node("ul");
  form.append(label, search);
  panel.append(form, places, status, amounts);

  async function reserve(location) {
    const buttons = [search, ...places.querySelectorAll("button")];
    buttons.forEach(button => { button.disabled = true; });
    amounts.replaceChildren();
    status.textContent = tr("Enviando la reserva…", "Sending the reservation…");
    try {
      const result = await api(sharedWorkshopLotPath(run, lot) + "/reserve", location.ref);
      status.textContent = deliveryMessage(result);
      if (result.status === "done" && result.result?.uri) {
        status.append(" ", referenceLink(result.result, tr("Abrir reserva de inventario", "Open inventory reservation")));
        const number = new Intl.NumberFormat(lang);
        for (const line of result.details?.lines || []) {
          amounts.append(node("li", line.line_id + ", " + tr("Reservado: ", "Reserved: ") + number.format(line.reserved) +
            " " + line.unit + tr(", pendiente: ", ", remaining: ") + number.format(line.missing) + " " + line.unit));
        }
      }
    } catch {
      status.textContent = deliveryMessage({ status: "failed" });
    } finally {
      buttons.forEach(button => { button.disabled = false; });
    }
  }

  form.onsubmit = async event => {
    event.preventDefault();
    places.replaceChildren();
    amounts.replaceChildren();
    status.textContent = tr("Buscando ubicaciones…", "Looking up locations…");
    search.disabled = true;
    try {
      const result = await api("/api/lots/inventory-locations?" + new URLSearchParams({ query: query.value.trim() }));
      if (result.status === "unavailable") throw Error();
      status.textContent = result.locations.length ? "" : tr("No se encontraron ubicaciones.", "No locations found.");
      for (const location of result.locations) {
        const button = node("button", tr("Reservar en ", "Reserve at ") + location.path);
        button.type = "button";
        button.onclick = () => reserve(location);
        const row = node("li");
        row.append(button);
        places.append(row);
      }
    } catch {
      status.textContent = tr("No se pudo consultar el inventario.", "Could not read the inventory.");
    } finally {
      search.disabled = false;
    }
  };
  return panel;
}

function sharedWorkshopPurchases(run, lot) {
  const panel = node("details", undefined, "shared-workshop-purchases");
  panel.append(node("summary", tr("Seguir compras pendientes", "Track outstanding purchases")));
  const form = node("form", undefined, "actions");
  const currencyLabel = node("label", tr("Moneda", "Currency"));
  const currency = node("input");
  currency.value = "EUR";
  currency.required = true;
  currencyLabel.append(currency);
  const referenceLabel = node("label", tr("Referencia de compra (opcional)", "Purchase reference (optional)"));
  const reference = node("input");
  referenceLabel.append(reference);
  const button = node("button", tr("Enviar a seguimiento", "Send for tracking"));
  button.type = "submit";
  const status = node("p", undefined, "help");
  status.setAttribute("role", "status");
  form.append(currencyLabel, referenceLabel, button);
  panel.append(form, status);
  form.onsubmit = async event => {
    event.preventDefault();
    button.disabled = true;
    status.textContent = tr("Consultando y enviando las cantidades pendientes…", "Checking and sending outstanding quantities…");
    try {
      const result = await api(sharedWorkshopLotPath(run, lot) + "/purchases", { currency: currency.value, order_ref: reference.value });
      if (result.status === "done" && result.result?.uri) {
        status.replaceChildren(referenceLink(result.result, tr("Abrir seguimiento de compras", "Open purchase tracking")));
      } else {
        status.textContent = deliveryMessage(result);
      }
    } catch {
      status.textContent = deliveryMessage({ status: "failed" });
    } finally {
      button.disabled = false;
    }
  };
  return panel;
}

function sharedWorkshopClosure(run) {
  const panel = node("details", undefined, "shared-workshop-closure");
  panel.append(node("summary", tr("Simular cierre de un recurso", "Simulate a resource closure")));
  const form = node("form", undefined, "actions");
  const resource = node("select");
  resource.append(...run.problem.resources.map(name => new Option(name, name)));
  const resourceLabel = node("label", tr("Recurso", "Resource"));
  resourceLabel.append(resource);
  form.append(resourceLabel);
  const fields = [tr("Inicio", "Start"), tr("Fin", "End")].map((title, index) => {
    const input = node("input");
    input.type = "number";
    input.min = index;
    input.value = index;
    input.step = "1";
    input.required = true;
    const label = node("label", title + " (" + run.result.unit + ")");
    label.append(input);
    form.append(label);
    return input;
  });
  const cutoff = node("input");
  cutoff.type = "number";
  cutoff.name = "cutoff";
  cutoff.min = "0";
  cutoff.step = "1";
  if (run.result.schedule.length) {
    const label = node("label", tr("Corte opcional, ", "Optional cutoff, ") + run.result.unit);
    cutoff.setAttribute("aria-describedby", "shared-cutoff-" + run.id);
    label.append(cutoff);
    form.append(label);
    const help = node("p", tr("El corte mantiene el recurso y el inicio de los pedidos ya iniciados.",
      "The cutoff preserves the resource and start of orders already underway."), "help");
    help.id = "shared-cutoff-" + run.id;
    panel.append(help);
  }
  const button = node("button", tr("Calcular variante", "Calculate variant"));
  button.type = "submit";
  const status = node("p", undefined, "help");
  status.setAttribute("role", "status");
  form.append(button);
  panel.append(form, status);
  form.onsubmit = async event => {
    event.preventDefault();
    const version = epoch;
    button.disabled = true;
    status.textContent = tr("Calculando cierre…", "Calculating closure…");
    try {
      const [start, end] = fields.map(input => input.valueAsNumber);
      const variant = await api("/api/records/" + encodeURIComponent(run.id) + "/shared-workshop/variant",
        { resource: resource.value, start, end, cutoff: cutoff.value === "" ? null : cutoff.valueAsNumber,
          seconds: Number($("seconds").value) });
      if (epoch === version && panel.isConnected) await openRecord(variant.id);
      await history();
    } catch (error) {
      status.textContent = error.status === 422 ? tr("Indica un final posterior al inicio.",
        "Enter an end time after the start.") : tr("No se pudo calcular la variante. Puedes reintentar.",
        "Could not calculate the variant. You can retry.");
    } finally {
      button.disabled = false;
    }
  };
  return panel;
}

function sharedWorkshopMaterials(update) {
  const panel = node("details");
  panel.append(node("summary", tr("Reservas y recepciones consultadas", "Reservations and receipts checked")));
  if (!update.lines.length) {
    panel.append(node("p", tr("Sin entregas registradas. Se usó la preparación del lote.",
      "No deliveries on record. The saved preparation was used."), "help"));
    return panel;
  }
  const numbers = new Intl.NumberFormat(lang);
  const items = node("ul", undefined, "shared-workshop-materials");
  for (const line of update.lines) {
    const quantity = value => numbers.format(value) + " " + line.unit;
    const item = node("li", line.line_id + ", " + tr("Usado: ", "Used: ") + quantity(line.available) +
      tr(", reservado: ", ", reserved: ") + quantity(line.reserved) +
      tr(", recibido: ", ", received: ") + quantity(line.received));
    if (line.checking) {
      item.append(tr(", por comprobar: ", ", to check: ") + quantity(line.checking));
      if (line.estimated) item.append(tr(", se mantuvo la estimación", ", saved estimate retained"));
    }
    for (const source of line.sources) {
      const label = source.kind === "reservation" ? tr("Abrir reserva", "Open reservation") :
        tr("Abrir envío", "Open shipment") + (source.order_ref ? ", " + source.order_ref : "");
      item.append(", ", referenceLink(source.ref, label));
    }
    items.append(item);
  }
  for (const ref of update.unread) {
    const item = node("li", tr("Envío pendiente de lectura", "Shipment could not be read") + ", ");
    item.append(referenceLink(ref, tr("Abrir envío", "Open shipment")));
    items.append(item);
  }
  panel.append(items);
  return panel;
}

function sharedWorkshopProjects(run, endpoint = "projects") {
  const panel = node("div", undefined, "shared-workshop-projects");
  const actions = {
    projects: [
      tr("Vincular cálculo en los proyectos de origen", "Link schedule in source projects"),
      tr("Vinculando en Atlas…", "Linking in Atlas…"),
      tr("Cálculo vinculado en Atlas.", "Schedule linked in Atlas."),
      tr("Abrir proyecto de ", "Open project for "),
    ],
    tables: [
      tr("Guardar CSV por proyecto", "Save CSV per project"),
      tr("Guardando secuencias…", "Saving sequences…"),
      tr("Secuencias guardadas en Atlas.", "Sequences saved in Atlas."),
      tr("Abrir CSV de ", "Open CSV for "),
    ],
    calendars: [
      tr("Guardar calendarios en Atlas", "Save calendars in Atlas"),
      tr("Guardando calendarios…", "Saving calendars…"),
      tr("Calendarios guardados en Atlas.", "Calendars saved in Atlas."),
      tr("Abrir calendario de ", "Open calendar for "),
    ],
  };
  const [title, pending, complete, linkLabel] = actions[endpoint];
  const button = node("button", title);
  button.type = "button";
  const status = node("p", undefined, "help");
  status.setAttribute("role", "status");
  const list = node("ul", undefined, "shared-workshop-lots");
  button.onclick = async () => {
    button.disabled = true;
    status.textContent = pending;
    try {
      const { projects } = await api("/api/records/" + encodeURIComponent(run.id) + "/shared-workshop/" + endpoint, {});
      list.replaceChildren(...projects.map(project => {
        const row = node("li");
        if (project.ok) {
          row.append(referenceLink(project, linkLabel + project.title));
        } else {
          row.textContent = project.title + tr(", pendiente de reintento", ", retry needed");
        }
        return row;
      }));
      if (projects.every(project => project.ok)) {
        status.textContent = complete;
      } else {
        status.textContent = tr("Hay proyectos pendientes. Puedes reintentar.", "Some projects are pending. You can retry.");
      }
    } catch {
      status.textContent = tr("No se ha podido completar el envío a Atlas. Puedes reintentar.",
        "Could not complete the request to Atlas. You can retry.");
    } finally {
      button.disabled = false;
    }
  };
  panel.append(button, status, list);
  return panel;
}

const HUES = [75, 200, 25, 140, 300, 250];
function niceStep(total, unit) {
  const minutes = minutesOf(unit) || 1;
  const steps = minutesOf(unit) ? [5, 10, 15, 30, 60, 120, 180, 240, 360, 480, 720, 1440, 2880, 7200, 10080, 20160, 43200].map(step => step / minutes) : [];
  return steps.find(step => step >= 1 && total / step <= 9) || Math.max(1, 10 ** Math.floor(Math.log10(total / 2)) * (total / 10 ** Math.floor(Math.log10(total / 2)) > 9 ? 5 : 1));
}
// Hours when everything is closed take no room, so two hours of work a day still read as work.
function timeScale(run) {
  const r = run.result, plan = run.problem, end = r.makespan;
  let shut = plan.resources.map(name => windows(r.closed_periods || plan.unavailability, name))
    .reduce((left, right) => left.flatMap(a => right.map(b => ({ start: Math.max(a.start, b.start), end: Math.min(a.end, b.end) })).filter(gap => gap.start < gap.end)))
    .map(gap => ({ start: gap.start, end: Math.min(gap.end, end) })).filter(gap => gap.start < gap.end);
  const lost = shut.reduce((sum, gap) => sum + gap.end - gap.start, 0);
  if (lost < end * .3) shut = [];
  const total = end - (shut.length ? lost : 0) || 1;
  const at = value => `${100 * (value - shut.reduce((sum, gap) => sum + Math.max(0, Math.min(value, gap.end) - gap.start), 0)) / total}%`;
  const start = plan.calendar?.start ? new Date(plan.calendar.start) : null;
  const minutes = minutesOf(r.unit);
  const marks = [];
  if (start && minutes) {
    const day = new Intl.DateTimeFormat(lang, { weekday: "short", day: "numeric" }), hour = new Intl.DateTimeFormat(lang, { hour: "2-digit", minute: "2-digit" });
    const when = value => new Date(start.getTime() + value * minutes * 60000);
    const short = end * minutes < 2160;
    const step = short ? niceStep(end, r.unit) : 1440 / minutes;
    const midnight = short ? 0 : (1440 - start.getHours() * 60 - start.getMinutes()) / minutes;
    marks.push([shut[0]?.start === 0 ? shut[0].end : 0, short ? hour.format(start) : day.format(start)]);
    for (let value = midnight || step; value < end; value += step) {
      const gap = shut.find(gap => gap.start <= value && value < gap.end);
      const place = gap ? gap.end : value;
      if (place < end) marks.push([place, short ? hour.format(when(value)) : day.format(when(value))]);
    }
  } else {
    const step = niceStep(end, r.unit);
    for (let value = 0; value <= end; value += step) marks.push([value, value ? span(value, r.unit) : "0"]);
  }
  return { at, marks };
}
function drawTimeline(run) {
  const r = run.result;
  const timeline = node("div", undefined, "timeline");
  timeline.dataset.look = "data";
  timeline.setAttribute("aria-label", tr("Cronograma por recurso", "Resource timeline"));
  const { at, marks } = timeScale(run);
  const ticks = node("div", undefined, "ticks");
  let previous = -1;
  for (const [value, label] of marks) {
    const place = parseFloat(at(value));
    if (place - previous < 9 && previous >= 0) continue;
    previous = place;
    const mark = node("span", label);
    mark.style.left = at(value);
    if (place > 94) mark.className = "last";
    ticks.append(mark);
  }
  timeline.append(ticks);
  const families = [...new Set(run.problem.jobs.map(job => job.family || ""))].sort();
  const jobs = new Map(run.problem.jobs.map(job => [job.id, job]));
  const bars = new Map();
  for (const resource of run.problem.resources) {
    const lane = node("div", undefined, "lane");
    const name = node("span", resource);
    name.title = resource;
    const track = node("div", undefined, "track");
    for (const [value] of marks.slice(1)) {
      const line = node("i");
      line.style.left = at(value);
      track.append(line);
    }
    for (const period of windows(r.closed_periods || run.problem.unavailability, resource)) {
      const end = Math.min(period.end, r.makespan);
      const size = parseFloat(at(end)) - parseFloat(at(period.start));
      if (period.start >= end || size < .05) continue;
      const block = node("span", undefined, "unavailable");
      block.dataset.word = size > 6 ? tr("cerrado", "closed") : "";
      block.style.left = at(period.start);
      block.style.width = size + "%";
      block.title = tr("Cerrado: ", "Closed: ") + instant(run.problem, period.start, r.unit) + " – " + instant(run.problem, period.end, r.unit);
      track.append(block);
    }
    for (const row of r.schedule.filter(x => x.resource === resource).sort((a, b) => a.start - b.start)) {
      if (row.setup) {
        const setup = node("span", undefined, "setup");
        setup.style.left = at(row.setup.start);
        setup.style.width = parseFloat(at(row.setup.end)) - parseFloat(at(row.setup.start)) + "%";
        setup.title = tr(`Preparación de ${row.job}: `, `Setup for ${row.job}: `) + span(row.setup.end - row.setup.start, r.unit);
        track.append(setup);
      }
      const job = jobs.get(row.job);
      const bar = node("button", undefined, "bar");
      bar.append(node("span", row.job));
      bar.type = "button";
      bar.style.setProperty("--hue", HUES[families.indexOf(job.family || "") % HUES.length]);
      bar.setAttribute("aria-label", tr("Ver pedido ", "Show job ") + row.job);
      bar.setAttribute("aria-pressed", "false");
      if (job.due != null && row.end > job.due) bar.classList.add("late");
      bars.set(row.job, bar);
      bar.style.left = at(row.start);
      bar.style.width = parseFloat(at(row.end)) - parseFloat(at(row.start)) + "%";
      bar.title = `${row.job}\n${instant(run.problem, row.start, r.unit)} – ${instant(run.problem, row.end, r.unit)}`
        + (job.due != null ? `\n${tr("Entrega", "Due")}: ${instant(run.problem, job.due, r.unit)}` : "") + (job.family ? `\n${job.family}` : "");
      track.append(bar);
    }
    lane.append(name, track);
    timeline.append(lane);
  }
  // Pointing at a job leaves lit what it waits for and what waits for it.
  function trace(id) {
    const kin = new Set(id == null ? [] : [...jobs.get(id).after, ...run.problem.jobs.filter(job => job.after.includes(id)).map(job => job.id)]);
    for (const [key, bar] of bars) bar.classList.toggle("kin", kin.has(key) || key === id);
    timeline.classList.toggle("tracing", kin.size > 0);
  }
  for (const [id, bar] of bars) {
    bar.onpointerenter = bar.onfocus = () => trace(id);
    bar.onpointerleave = bar.onblur = () => trace(null);
  }
  return { timeline, bars };
}
function fitReview(run) {
  const block = node("div", undefined, "plan-side-fit");
  const said = node("p", run.fit.answer.text[lang], "fit-answer");
  said.dataset.verdict = run.fit.answer.verdict;
  block.append(said);
  return block;
}

function drawPlan(run, heading, alone = false) {
  const r = run.result;
  const section = node("article", undefined, "plan");
  const side = node("div", undefined, "plan-side");
  const priority = run.problem.objective === "tardiness_then_makespan" ? tr("Entregas primero", "Due times first") : tr("Tiempo total primero", "Total time first");
  if (alone) $("run-side").replaceChildren(side);
  else section.append(side);
  if (!alone) side.append(node("h3", heading || priority));
  if (run.fit) side.append(fitReview(run));
  const status = node("p", labels[r.status] || r.status, "status");
  status.dataset.state = r.status;
  if (!run.fit) side.append(status);
  if (run.deadline_review) side.append(deadlineReview(run));
  if (run.shared_workshop) section.append(sharedWorkshopSummary(run));
  if (!r.schedule.length) {
    const empty = node("div", undefined, "h-vacio");
    empty.append(node("b", labels[r.status] || r.status), node("p", r.status === "infeasible"
      ? tr("Los límites obligatorios, los cierres y el horizonte no se pueden cumplir a la vez.", "The hard deadlines, closures and horizon cannot all be met.")
      : tr("La búsqueda ha llegado a su límite de tiempo. Dale más segundos.", "The search reached its time limit. Give it more seconds.")));
    if (r.status === "infeasible" && run.problem.jobs.some(job => job.deadline != null)) {
      empty.append(deadlineVariantAction(run));
    }
    const back = node("button", tr("Cambiar los pedidos", "Change the jobs"));
    back.type = "button";
    back.onclick = () => show("edit");
    empty.append(back);
    section.append(empty);
    return section;
  }
  const { timeline, bars } = drawTimeline(run);
  section.append(timeline);
  const calendarText = node("ul", undefined, "calendar-summary");
  for (const resource of run.problem.resources)
    for (const period of windows(r.closed_periods || run.problem.unavailability, resource))
      calendarText.append(node("li", tr(`${resource}: sin disponibilidad ${period.start}–${period.end} ${r.unit}`, `${resource}: unavailable ${period.start}–${period.end} ${r.unit}`)));
  for (const row of r.schedule.filter(item => item.setup))
    calendarText.append(node("li", tr(`Preparación de ${row.job} en ${row.resource}: ${row.setup.start}–${row.setup.end} ${r.unit}`, `Setup for ${row.job} on ${row.resource}: ${row.setup.start}–${row.setup.end} ${r.unit}`)));
  for (const pool of r.summary?.shared || []) {
    const used = pool.available ? Math.round((100 * pool.work) / pool.available) : 0;
    calendarText.append(node("li", tr(`${pool.id}: ocupación ${used} %, como mucho ${pool.peak} de ${pool.capacity} a la vez`, `${pool.id}: ${used}% busy, at most ${pool.peak} of ${pool.capacity} at once`)));
  }
  const closures = calendarText.childElementCount;
  const wrap = node("div", undefined, "table-scroll");
  wrap.tabIndex = 0;
  wrap.setAttribute("role", "region");
  wrap.setAttribute("aria-label", tr("Tabla del resultado", "Result table"));
  const table = node("table");
  const header = node("tr");
  for (const title of [tr("Pedido", "Job"), tr("Recurso", "Resource"), tr("Inicio", "Start"), tr("Fin", "End"), tr("Retraso", "Lateness"), ""])
    header.append(node("th", title));
  const thead = node("thead");
  thead.append(header);
  table.append(thead);
  const tbody = node("tbody");
  const pinLabel = tr("Fijar y editar", "Pin and edit");
  const linkStatus = node("p", undefined, "job-link-status help");
  linkStatus.setAttribute("role", "status");
  const dueByJob = new Map(run.problem.jobs.map(job => [job.id, job.due]));
  const sequence = [];
  for (const row of [...r.schedule].sort(
    (a, b) => a.start - b.start || a.job.localeCompare(b.job),
  )) {
    const tableRow = node("tr");
    tableRow.tabIndex = -1;
    tableRow.dataset.job = row.job;
    const due = dueByJob.get(row.job);
    const delay = due == null ? null : Math.max(0, row.end - due);
    for (const v of [
      row.job,
      row.resource,
      instant(run.problem, row.start, r.unit),
      instant(run.problem, row.end, r.unit),
      due == null ? tr("Sin fecha", "No date") : delay ? span(delay, r.unit) : tr("A tiempo", "On time"),
    ])
      tableRow.append(node("td", String(v), delay && tableRow.cells.length === 4 ? "late" : undefined));
    const pin = node("button", pinLabel);
    pin.type = "button";
    pin.setAttribute("aria-label", pinLabel + " \u00b7 " + row.job);
    pin.onclick = () => {
      const draft = structuredClone(run.problem);
      const index = draft.jobs.findIndex(job => job.id === row.job);
      draft.jobs[index].fixed_resource = row.resource;
      draft.jobs[index].fixed_start = row.start;
      install(draft);
      showJobCard(index);
      moveTo($("jobs").tBodies[0].rows[index].querySelector("input"));
      message(tr("Pedido fijado en el borrador.", "Job fixed in the draft."));
    };
    const shareLabel = tr("Copiar dirección", "Copy address");
    const share = node("button", shareLabel);
    share.type = "button";
    share.setAttribute("aria-label", shareLabel + ", " + row.job);
    share.onclick = async () => {
      const uri = run.uri + "#" + encodeURIComponent("job:" + row.job);
      try {
        await navigator.clipboard.writeText(uri);
        linkStatus.textContent = tr("Dirección copiada: ", "Address copied: ") + row.job;
      } catch {
        linkStatus.textContent = uri;
      }
    };
    const actions = node("div", undefined, "sequence-row-actions");
    actions.append(pin, share);
    const origin = run.shared_workshop?.jobs[row.job];
    if (origin) {
      const link = node("a", tr("Abrir pedido de origen", "Open original order"));
      link.href = "#/record/" + origin.lot_uri.split("/").at(-1) + "?job=" + encodeURIComponent(origin.job);
      actions.append(link);
    }
    tableRow.appendChild(node("td")).append(actions);
    tbody.append(tableRow);
    sequence.push({ job: row.job, element: tableRow, resource: row.resource, late: delay > 0 });
  }
  table.append(tbody);
  wrap.append(table);
  const filters = sequenceFilters(run.problem.resources, sequence, wrap);
  function choose(id) {
    for (const [key, bar] of bars) bar.setAttribute("aria-pressed", String(key === id));
    for (const row of sequence) row.element.setAttribute("aria-selected", String(row.job === id));
  }
  for (const row of sequence) {
    bars.get(row.job).onclick = () => { choose(row.job); filters.reveal(row); };
    row.element.onclick = () => choose(row.job);
  }
  section.append(filters.panel, wrap, linkStatus);
  if (closures) {
    const more = node("details", undefined, "plan-out");
    more.append(node("summary", tr("Cierres y preparaciones", "Closures and setups")), calendarText);
    section.append(more);
  }
  const { due, on_time, late } = r.summary || { due: 0, late: [] };
  side.append(run.fit ? figures(run.fit.answer.facts.map(fact => [fact.label[lang], fact.value])) : figures([
    [tr("Acaba en", "Finishes in"), run.problem.calendar?.start ? instant(run.problem, r.makespan, r.unit) : span(r.makespan, r.unit)],
    [tr("Entregas", "Due dates"), !due ? tr("Ninguna", "None") : late.length
      ? shortcutTo(tr(`${late.length} con retraso de ${due}`, `${late.length} late of ${due}`), () => filters.show({ lateOnly: true })) : tr(`${on_time} a tiempo`, `${on_time} on time`)],
    r.weighted_tardiness ? [tr("Retraso ponderado", "Weighted lateness"), span(r.weighted_tardiness, r.unit)] : null,
    alone ? [tr("Prioridad", "Priority"), priority] : null,
    r.verified ? null : [tr("Comprobación", "Check"), tr("Sin comprobar", "Not verified")],
  ]));
  if (run.fit?.tasks.some(task => task.late_minutes)) {
    const list = node("ul");
    for (const task of run.fit.tasks.filter(task => task.late_minutes)) list.append(node("li", task.title + ", " + span(task.late_minutes, "min") + tr(" tarde", " late")));
    side.append(list);
  }
  if (r.summary && r.summary.resources.length > 1) side.append(drawCapacity(r, filters.show));
  side.append(replanControls(run));
  const csvLink = node("a", tr("Descargar CSV", "Download CSV"), "h-btn");
  csvLink.href = "/api/records/" + encodeURIComponent(run.id) + "/table.csv";
  csvLink.download = "";
  const out = node("div", undefined, "plan-out");
  out.append(csvLink, projectFileAction(run.id));
  section.append(out);
  return section;
}
let comparisonBase = null;

function adjustLotQuantity(lineId, fromAddress = false) {
  const input = [...$("lot-quantities").querySelectorAll("[data-line]")].find(field => field.dataset.line === lineId);
  if (!input) return false;
  $("lot-scenarios").open = true;
  if (input.closest(".lot-material-line").hidden) {
    $("lot-shortages-only").checked = false;
    updateLotReadiness();
  }
  if (fromAddress) arrive(input, lineId);
  else moveTo(input);
  return true;
}

function jobLink(runId, job, label) {
  const link = node("a", label);
  link.href = "#/record/" + encodeURIComponent(runId) + "?job=" + encodeURIComponent(job);
  return link;
}

function materialImpact(record, review, runs) {
  const section = node("section", undefined, "lot-impact");
  section.append(node("h4", tr("Pedidos afectados por falta de material", "Jobs affected by material shortages")));
  const affected = new Map();
  const linkedLines = new Set();
  for (const piece of review.affected) {
    if (!affected.has(piece.job)) affected.set(piece.job, []);
    affected.get(piece.job).push(piece);
    linkedLines.add(piece.line_id);
  }
  const unlinked = (review.shortages || []).filter(part => !linkedLines.has(part.line_id));
  const deferred = new Map((review.deferred || []).map(item => [item.job, item.waiting_for]));
  for (const name of deferred.keys()) if (!affected.has(name)) affected.set(name, []);
  if (!affected.size) {
    section.append(node("p", review.shortages?.length
      ? tr("Hay material pendiente sin un pedido asociado.", "Some outstanding materials have no linked job.")
      : tr("Hay material suficiente para todos los pedidos.", "There is enough material for every job.")));
  }
  function shortageList(pieces) {
    const shortages = node("ul", undefined, "lot-impact-parts");
    for (const part of pieces) {
      const shortage = node("li");
      const source = referenceLink(part.part_ref, tr("Abrir pieza ", "Open part ") + partName(part));
      const arrival = part.available_at ?? review.available_at;
      shortage.append(source, tr(", faltan ", ", missing ") + part.missing + " " + part.unit);
      if (!review.only_available) shortage.append(tr(". Llegada en ", ". Arrives at ") + arrival + " " + review.unit);
      const adjust = node("button", tr("Ajustar cantidad", "Adjust quantity"));
      adjust.type = "button";
      adjust.setAttribute("aria-label", tr("Ajustar disponibilidad de ", "Adjust availability for ") + part.line_id);
      adjust.onclick = () => adjustLotQuantity(part.line_id);
      shortage.append(" (" + tr("revisión ", "revision ") + part.part_ref.revision + ")", adjust);
      const lotId = lotRecordId(runs[0].problem.lot);
      if (lotId) {
        const material = node("a", tr("Ver material del lote", "Open material in lot"));
        material.href = "#/record/" + encodeURIComponent(lotId) + "?material=" + encodeURIComponent(part.line_id);
        shortage.append(", ", material);
      }
      shortages.append(shortage);
    }
    return shortages;
  }
  const allocations = runs.map(run => new Map(run.result.schedule.map(row => [row.job, row])));
  const list = node("ul", undefined, "lot-impact-jobs");
  for (const [job, pieces] of affected) {
    const row = node("li", undefined, "lot-impact-job");
    row.append(jobLink(deferred.has(job) ? record.base_id : record.variant_id, job, job));
    const timings = node("div", undefined, "lot-impact-times");
    const scenarios = [[record.base_id, tr("Base", "Baseline")], [record.variant_id, tr("Variante", "Variant")]];
    for (const [index, [runId, title]] of scenarios.entries()) {
      if (index === 1 && deferred.has(job)) {
        timings.append(node("span", title + ", " + tr("Aplazado", "Deferred")));
        continue;
      }
      const allocation = allocations[index].get(job);
      const time = allocation ? allocation.start + "–" + allocation.end + " " + review.unit
        : tr("Sin asignar", "Unscheduled");
      const link = jobLink(runId, job, title + " " + time);
      link.setAttribute("aria-label", title + ", " + job + ", " + time);
      timings.append(link);
    }
    row.append(timings);
    const predecessors = deferred.get(job) || [];
    if (predecessors.length) {
      const waiting = node("p", tr("Espera a ", "Waiting for "));
      predecessors.forEach((name, index) => {
        if (index) waiting.append(", ");
        waiting.append(jobLink(record.base_id, name, name));
      });
      row.append(waiting);
    }
    if (pieces.length) row.append(shortageList(pieces));
    list.append(row);
  }
  if (affected.size) section.append(list);
  if (unlinked.length) {
    if (affected.size) section.append(node("p", tr("Material pendiente sin pedido asociado", "Outstanding materials without a linked job")));
    section.append(shortageList(unlinked));
  }
  return section;
}

function lotCalendarSummary(lot) {
  const section = node("div", undefined, "lot-calendar-summary");
  if (!lot.calendar) {
    section.append(node("p", tr("Para mostrar las fechas usa segundos, minutos, horas o días.",
      "Use seconds, minutes, hours or days to show calendar dates.")));
    return section;
  }
  const clock = new Intl.DateTimeFormat(lang, { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" });
  const date = new Intl.DateTimeFormat(lang, { dateStyle: "medium", timeZone: "UTC" });
  const list = node("ul");
  const unavailable = tr("Sin asignaciones con fecha", "No dated assignments");
  if (lot.calendar.requested_by) {
    list.append(node("li", tr("Fecha solicitada: ", "Requested date: ") +
      date.format(new Date(lot.calendar.requested_by + "T00:00:00Z"))));
  }
  list.append(
    node("li", tr("Fin de la base: ", "Baseline finish: ") +
      (lot.calendar.base_finish ? clock.format(new Date(lot.calendar.base_finish + "Z")) : unavailable)),
    node("li", (lot.deferred?.length ? tr("Fin de los pedidos incluidos: ", "Included orders finish: ")
      : tr("Fin de la variante: ", "Variant finish: ")) +
      (lot.calendar.variant_finish ? clock.format(new Date(lot.calendar.variant_finish + "Z")) : unavailable)),
  );
  section.append(list);
  return section;
}

function scheduleImpacts(record) {
  const impact = record.schedule_impacts;
  const section = node("section", undefined, "lot-impact");
  section.dataset.scheduleImpacts = impact.status;
  if (impact.status !== "compared") {
    section.append(node("p", impact.status === "different_units"
      ? tr("Las unidades son distintas. No se comparan los tiempos.", "Time units differ. Times are not compared.")
      : tr("Se necesitan dos planes factibles verificados para explicar los cambios.", "Two verified feasible plans are required to explain changes.")));
    return section;
  }
  const time = value => span(value, impact.unit);
  const kinds = {
    direct: tr("Directo", "Direct"),
    indirect: tr("Indirecto", "Indirect"),
    mixed: tr("Directo e indirecto", "Direct and indirect"),
    unattributed: tr("Motivo sin determinar", "Reason undetermined"),
  };
  section.append(node("h4", tr("Pedidos que terminan más tarde", "Jobs finishing later")),
    node("p", tr("Se muestra qué impide mantener el horario anterior con el orden elegido. Otro orden podría dar un resultado distinto.",
      "These constraints block the earlier slot in the chosen sequence. Another sequence could give a different result.")));
  const list = node("ul", undefined, "lot-impact-jobs");
  for (const item of impact.jobs) {
    const entry = node("li", undefined, "lot-impact-job");
    entry.dataset.impact = item.kind;
    entry.append(jobLink(record.variant_id, item.job, item.job), ", +" + time(item.finish_delta) + ", " + kinds[item.kind]);
    const times = node("p", undefined, "lot-impact-times");
    times.append(jobLink(record.base_id, item.job, tr("Fin anterior ", "Previous finish ") + time(item.base_finish)),
      jobLink(record.variant_id, item.job, tr("Nuevo fin ", "New finish ") + time(item.variant_finish)));
    entry.append(times);
    if (item.resource_changed) entry.append(node("p", tr("También cambia el recurso asignado.", "The assigned resource also changes.")));
    if (item.duration_delta !== 0) entry.append(node("p", tr("Duración ", "Duration ") + (item.duration_delta > 0 ? "+" : "") + time(item.duration_delta)));
    for (const b of item.blockers) {
      const line = node("p");
      if (b.kind === "closure") {
        line.append(tr("Cierre de ", "Closure on ") + b.resource + ", " + tr("de ", "from ") + time(b.start) + tr(" a ", " to ") + time(b.until));
      } else if (b.kind === "release" || b.kind === "fixed_start") {
        line.append((b.kind === "release" ? tr("Disponible desde ", "Available from ") : tr("Inicio fijado en ", "Start fixed at ")) + time(b.until));
      } else if (b.kind === "precedence" || b.kind === "new_precedence") {
        line.append(b.kind === "precedence" ? tr("Depende de ", "Depends on ") : tr("Nueva dependencia de ", "New dependency on "),
          jobLink(record.variant_id, b.job, b.job), tr(" que termina en ", " finishing at ") + time(b.until));
      } else {
        line.append(b.resource + tr(" después de ", " after "), jobLink(record.variant_id, b.job, b.job),
          b.gap ? tr(", cambio de familia ", ", changeover ") + time(b.gap) : "",
          tr(", disponible en ", ", available at ") + time(b.until));
      }
      entry.append(line);
    }
    if (item.unexplained_wait) entry.append(node("p", tr("Espera sin explicar ", "Unexplained wait ") + time(item.unexplained_wait)));
    list.append(entry);
  }
  section.append(list);
  return section;
}

function drawComparison(record, runs) {
  const section = node("div");
  section.append(node("h3", tr("Cambios entre escenarios", "Changes between scenarios")));
  const lot = record.lot_review;
  if (lot) {
    const hasClosures = Boolean(lot.variant_closures?.length);
    section.append(node("h4", hasClosures ? tr("Material y capacidad", "Materials and capacity") : lot.only_available
      ? tr("Material completo y disponible", "Full supply and available materials")
      : tr("Material completo y reserva parcial", "Full supply and partial reservation")));
    if (hasClosures) {
      section.append(node("p", tr("Cierres adicionales en la variante", "Extra closures in the variant")));
      const periods = node("ul");
      periods.append(...lot.variant_closures.map(({ resource, start, end }) =>
        node("li", resource + ", " + start + "–" + end + " " + lot.unit)));
      section.append(periods);
    }
    if (lot.deferred?.length) {
      const count = runs[1].problem.jobs.length;
      const included = count === 1 ? tr("1 pedido en la variante", "1 order in the variant")
        : tr(count + " pedidos en la variante", count + " orders in the variant");
      const deferred = lot.deferred.length === 1 ? tr("1 aplazado", "1 deferred")
        : tr(lot.deferred.length + " aplazados", lot.deferred.length + " deferred");
      section.append(node("p", included + ", " + deferred));
    } else {
      const delta = value => value == null ? tr("sin diferencia medible", "no measurable difference")
        : (value > 0 ? "+" : "") + value + " " + lot.unit;
      section.append(node("p", tr("Finalización: ", "Completion: ") + delta(lot.finish_delta) +
        tr(", retraso ponderado: ", ", weighted lateness: ") + delta(lot.tardiness_delta)));
    }
    if (lot.planning_start) section.append(lotCalendarSummary(lot));
    section.append(materialImpact(record, lot, runs));
    const actions = node("div", undefined, "actions");
    const lotId = lotRecordId(runs[0].problem.lot);
    if (lotId) {
      const original = node("a", tr("Volver al lote", "Back to lot"));
      original.href = "#/record/" + encodeURIComponent(lotId);
      actions.append(original);
    }
    const report = node("a", tr("Descargar comparación (CSV)", "Download comparison (CSV)"));
    report.href = "/api/records/" + encodeURIComponent(record.id) + "/table.csv";
    report.download = "";
    actions.append(report, projectFileAction(record.id, "csv", tr("Guardar comparación en Atlas", "Save comparison in Atlas")));
    if (lot.calendar?.variant_finish) {
      const calendar = node("a", tr("Descargar calendario (ICS)", "Download calendar (ICS)"));
      calendar.href = "/api/records/" + encodeURIComponent(record.id) + "/calendar.ics";
      calendar.download = "";
      actions.append(calendar, projectFileAction(record.id, "calendar", tr("Guardar calendario en Atlas", "Save calendar in Atlas")));
    }
    section.append(actions);
  }
  if (record.schedule_impacts && (record.schedule_impacts.status !== "compared" || record.schedule_impacts.jobs.length)) {
    section.append(scheduleImpacts(record));
  }
  if (!record.changes.length) {
    section.append(node("p", tr("Las asignaciones coinciden.", "The assignments match.")));
    return section;
  }
  const wrap = node("div", undefined, "table-scroll");
  wrap.tabIndex = 0;
  wrap.setAttribute("role", "region");
  wrap.setAttribute("aria-label", tr("Cambios por pedido", "Changes by job"));
  const table = node("table");
  const headings = table.createTHead().insertRow();
  for (const title of [tr("Pedido", "Job"), tr("Base", "Baseline"), tr("Variante", "Variant")]) {
    const th = node("th", title);
    th.scope = "col";
    headings.append(th);
  }
  const body = table.createTBody();
  for (const change of record.changes) {
    const row = body.insertRow();
    row.insertCell().textContent = change.job;
    for (const side of [change.base, change.variant]) {
      row.insertCell().textContent = side
        ? [
            side.resource, tr("acaba en ", "finishes in ") + span(side.end, side.unit),
            ...(side.tardiness ? [tr("retraso ", "late ") + span(side.tardiness, side.unit)] : []),
          ].join(", ")
        : tr("Sin asignar", "Unscheduled");
    }
  }
  wrap.append(table);
  section.append(wrap);
  return section;
}

function comparisonControls(run) {
  const controls = node("div", undefined, "actions");
  const base = node("button", tr("Usar como base", "Use as baseline"));
  base.type = "button";
  base.onclick = () => {
    comparisonBase = run;
    $("comparison").replaceChildren(comparisonControls(run));
  };
  controls.append(base);
  if (!comparisonBase) return controls;
  controls.append(node("p", tr("Base: ", "Baseline: ") + comparisonBase.name));
  if (comparisonBase.id !== run.id) {
    const compare = node("button", tr("Comparar con la base", "Compare with baseline"));
    compare.type = "button";
    compare.onclick = async () => {
      compare.disabled = true;
      const version = epoch;
      try {
        const saved = await api("/api/comparisons", { base_id: comparisonBase.id, variant_id: run.id });
        if (version === epoch) await openRecord(saved.id);
        await history();
      } catch (error) {
        message(error.message, true);
      } finally {
        compare.disabled = false;
      }
    };
    controls.append(compare);
  }
  return controls;
}

function showRuns(value, comparison = null) {
  runs = value;
  $("results").hidden = false;
  const lot = comparison?.lot_review;
  const headings = lot
    ? [tr("Material completo", "Full material supply"), lot.variant_closures?.length
      ? tr("Variante de taller", "Workshop variant")
      : lot.only_available ? tr("Material disponible", "Available materials") : tr("Reserva parcial", "Partial reservation")]
    : [];
  $("run-side").replaceChildren();
  $("export-run").hidden = false;
  if (comparison && !lot) headings.push(tr("Antes", "Before"), tr("Después", "After"));
  $("plans").replaceChildren(...runs.map((run, index) => drawPlan(run, headings[index], runs.length === 1)));
  $("comparison").replaceChildren();
  if (lot) $("plans").before($("comparison"));
  else $("plans").after($("comparison"));
  show("result");
  if (comparison) $("comparison").append(drawComparison(comparison, runs));
  const [a, b] = runs;
  if (a && !b) $("comparison").append(comparisonControls(a));
  if (a?.result.schedule.length && b?.result.schedule.length && !comparison?.lot_review?.deferred?.length) {
    $("plans").prepend(
      node(
        "p",
        tr(`Antes acababa en ${span(a.result.makespan, a.result.unit)} con ${span(a.result.weighted_tardiness, a.result.unit)} de retraso ponderado; ahora, en ${span(b.result.makespan, b.result.unit)} con ${span(b.result.weighted_tardiness, b.result.unit)}.`, `It finished in ${span(a.result.makespan, a.result.unit)} with ${span(a.result.weighted_tardiness, a.result.unit)} of weighted lateness; now in ${span(b.result.makespan, b.result.unit)} with ${span(b.result.weighted_tardiness, b.result.unit)}.`),
        "comparison-lead",
      ),
    );
  }
}
async function calculate(compare = false) {
  if (busy || !formValid()) return;
  const snapshot = structuredClone(problem),
    version = epoch;
  setBusy(true);
  message(compare ? tr("Calculando las dos prioridades…", "Calculating both priorities…") : tr("Calculando plan…", "Calculating plan…"));
  try {
    const objectives = compare
      ? ["tardiness_then_makespan", "makespan_then_tardiness"]
      : [snapshot.objective];
    const results = [];
    for (const objective of objectives)
      results.push(
        await api("/api/solve", {
          problem: { ...snapshot, objective },
          seconds: Number($("seconds").value),
        }),
      );
    if (epoch === version) {
      showRuns(results);
      setRecord(results.length === 1 ? { ...results[0], kind: "run" } : null);
      if (compare) {
        const saved = await api("/api/comparisons", {
          base_id: results[0].id,
          variant_id: results[1].id,
          name: snapshot.name + ", " + tr("Comparación de prioridades", "Priority comparison"),
        });
        if (epoch !== version) return;
        showRuns(results, saved);
        setRecord({ ...saved, kind: "comparison" });
      }
      moveTo($("results-heading"));
      message(tr("Cálculo guardado con sus condiciones originales.", "Run saved with its original inputs."));
    } else
      message(
        tr("Cálculo guardado en el historial. El borrador cambió: calcula de nuevo para actualizar el resultado.", "Run saved in history. The draft changed. Calculate again to update the result."),
      );
    await history();
  } catch (e) {
    message(e.message, true);
  } finally {
    setBusy(false);
  }
}
async function download(value, name) {
  try {
    const exported = await api("/api/exports", {
      document: value,
      kind: name.includes("problema") ? "problem" : "results",
    });
    if (!/^[A-Za-z0-9-]{1,64}$/.test(exported.id)) throw Error(tr("Dirección de exportación no válida", "Invalid export address"));
    const a = node("a");
    a.href = `/api/exports/${exported.id}`;
    a.download = exported.filename;
    a.textContent = tr("Descargar ", "Download ") + exported.filename;
    message(
      tr("Documento preparado. Su copia también queda conservada localmente. ", "Document ready. A copy was saved locally. "),
    );
    $("notice").append(document.createTextNode(" "), a);
    await history();
  } catch (error) {
    message(tr("No se pudo exportar: ", "Could not export: ") + error.message, true);
  }
}

let historyRevision = 0;
let savedDocuments = null;


function drawHistory() {
  if (!savedDocuments) return;
  const target = $("history");
  const terms = searchText($("history-query").value).trim().split(/\s+/).filter(Boolean);
  const lotsOnly = $("history-lots-only").checked;
  const items = savedDocuments.filter(item => {
    if (lotsOnly && !item.received_lot) return false;
    const name = searchText(item.name);
    return terms.every(term => name.includes(term));
  });
  if (!items.length) {
    const reason = savedDocuments.length
      ? tr("Ningún documento coincide con la búsqueda.", "No documents match the search.")
      : tr("Todavía no hay documentos guardados.", "There are no saved documents yet.");
    const lotReason = terms.length ? tr("Ningún lote recibido coincide con la búsqueda.", "No received lots match the search.")
      : tr("Todavía no hay lotes recibidos.", "There are no received lots yet.");
    target.replaceChildren(node("p", lotsOnly ? lotReason : reason, "help"));
    return;
  }
  if (lotsOnly) items.sort((a, b) => (a.requested_by || "9999").localeCompare(b.requested_by || "9999"));
  const labels = {
    problem: tr("Plan", "Plan"), run: tr("Orden", "Schedule"),
    export: tr("Exportación", "Export"), comparison: tr("Comparación", "Comparison"),
  };
  const day = new Intl.DateTimeFormat(lang, { day: "numeric", month: "short" });
  target.replaceChildren(...items.map(item => {
    const row = node("button", undefined, "h-fila history-row");
    row.type = "button";
    const detail = item.received_lot ? tr("Lote recibido", "Received lot") : labels[item.kind];
    const date = item.requested_by ? tr("para el ", "for ") + day.format(new Date(item.requested_by + "T12:00")) : day.format(new Date(item.created.replace(" ", "T") + "Z"));
    row.append(node("span", item.name), node("small", detail + ", " + date));
    row.title = item.name;
    row.dataset.record = item.id;
    if (item.kind !== "export") {
      row.dataset.hoardThing = item.uri;
      row.dataset.hoardType = item.kind === "comparison" ? "data" : "task";
      row.dataset.hoardTitle = item.name;
    }
    row.setAttribute("aria-current", String(current.endsWith("/" + item.id) || current.includes("/" + item.id + "?")));
    row.onclick = () => { panel(null); void openRecord(item.id, item.kind === "export" ? "export" : "record"); };
    return row;
  }));
}

async function history() {
  const revision = ++historyRevision;
  const target = $("history");
  if (!target.childElementCount) {
    target.append(node("p", tr("Cargando documentos guardados…", "Loading saved documents…"), "help"));
  }
  try {
    const items = (await api("/api/records")).filter(item =>
      ["problem", "run", "comparison", "export"].includes(item.kind),
    );
    if (revision !== historyRevision) return;
    savedDocuments = items;
    drawHistory();
  } catch {
    if (revision !== historyRevision) return;
    savedDocuments = null;
    target.replaceChildren(node("p", tr(
      "No se pudo cargar el historial. Pulsa Actualizar historial para reintentar.",
      "Could not load history. Select Refresh history to try again.",
    ), "help"));
  }
}

$("history-query").oninput = drawHistory;
$("history-lots-only").onchange = drawHistory;

function routeRecord() {
  const match = /^#\/(record|export)\/([A-Za-z0-9-]{1,64})(?:\?(.*))?$/.exec(location.hash);
  if (!match) return null;
  const query = new URLSearchParams(match[3]);
  return { type: match[1], id: match[2], job: query.get("job"), material: query.get("material") };
}

const wantedAtLoad = routeRecord();
let current = "";
let openRevision = 0;
let latestLotResultsRevision = 0;

function showLatestLotResults(record) {
  const revision = ++latestLotResultsRevision;
  const isOriginal = record?.kind === "problem" && lotRecordId(problem?.lot) === record.id;
  const endpoint = isOriginal ? lotEndpoint(problem.lot) : "";
  for (const [route, label, loading, empty, failed] of [
    ["latest-comparison", tr("Abrir última comparación", "Open latest comparison"),
      tr("Buscando la última comparación…", "Finding the latest comparison…"),
      tr("Todavía no hay una comparación guardada.", "There is no saved comparison yet."),
      tr("No se pudo consultar la última comparación.", "Could not load the latest comparison.")],
    ["latest-shared-workshop", tr("Abrir último cálculo conjunto", "Open latest shared schedule"),
      tr("Buscando el último cálculo conjunto…", "Finding the latest shared schedule…"), "",
      tr("No se pudo consultar el último cálculo conjunto.", "Could not load the latest shared schedule.")],
  ]) {
    const panel = $("lot-" + route);
    panel.hidden = !isOriginal;
    if (!isOriginal) continue;
    panel.textContent = loading;
    api(endpoint + route).then(saved => {
      if (revision !== latestLotResultsRevision) return;
      if (saved) {
        const link = node("a", label);
        link.href = "#/record/" + encodeURIComponent(saved.id);
        panel.replaceChildren(link);
      } else {
        panel.textContent = empty;
        panel.hidden = !empty;
      }
    }).catch(() => {
      if (revision === latestLotResultsRevision) panel.textContent = failed;
    });
  }
}

function setRecord(record, syncHash = true, { job, material } = {}) {
  const kind = record?.kind;
  current = record ? `#/${kind === "export" ? "export" : "record"}/${record.id}` : "";
  if (material && kind === "problem" && lotRecordId(problem?.lot) === record.id) {
    current += "?material=" + encodeURIComponent(material);
  } else if (job && (kind === "run" || kind === "problem")) {
    current += "?job=" + encodeURIComponent(job);
  }
  if (syncHash && location.hash !== current) {
    window.history.replaceState(null, "", current || location.pathname + location.search);
  }
  $("record-error").hidden = true;
  $("export-detail").hidden = kind !== "export";
  $("lot-panel").hidden = kind === "export" || !problem?.lot;
  sharedPanel.hidden = kind !== "problem" || !record || lotRecordId(problem?.lot) !== record.id;
  const editor = $("planner");
  const results = $("results");
  editor.hidden = !problem || kind === "export";
  if (!["run", "comparison"].includes(kind) && !runs.length) results.hidden = true;
  if (kind === "export") results.hidden = true;
  $("plan-heading").textContent = record?.name || problem?.name || tr("Plan de trabajo", "Work plan");
  document.title = (record?.name ? record.name + ", " : "") + "Dantzig";
  editing = kind === "problem" ? { id: record.id, uri: record.uri } : null;
  showSaving();
  for (const row of $("history").querySelectorAll("[data-record]")) row.setAttribute("aria-current", String(row.dataset.record === record?.id));
  $("results-heading").textContent = ["run", "comparison"].includes(kind) ? record.name : tr("Resultado", "Result");
  setRecordActions(record?.uri, { memory: kind !== "export", plan: kind === "problem" || kind === "run" });
  setRelated(kind === "export" ? null : record?.uri, record?.name);
  showLatestLotResults(record);
  if (kind === "problem") $("plan-proposal").setAttribute("uri", record.uri);
  else if (!record) $("plan-proposal").removeAttribute("uri");
  if (kind === "run" || kind === "comparison") show("result");
  else if (kind === "problem") show(material ? "lot" : "edit");
  else reviewViews();
}

const count = (total, es, en) => `${total} ${tr(es, en)}${total === 1 ? "" : "s"}`;
function showSaving() {
  $("save-as").hidden = !editing;
  $("plan-versions").hidden = !editing;
  $("state-line").textContent = problem ? count(problem.jobs.length, "pedido", "job") + ", " + count(problem.resources.length, "recurso", "resource")
    + (editing && !current ? tr(", cambios sin guardar", ", unsaved changes") : "") : "";
}
$("plan-versions").ontoggle = async event => {
  if (!event.target.open || !editing) return;
  const plan = editing, list = event.target.querySelector("ul");
  const found = await api(`/api/problems/${plan.id}/revisions`).catch(() => []);
  list.replaceChildren(...found.map(version => {
    const row = node("li", new Intl.DateTimeFormat(lang, { dateStyle: "medium", timeStyle: "short" }).format(new Date(version.saved.replace(" ", "T") + "Z")));
    const back = node("button", tr("Recuperar", "Restore"));
    back.type = "button";
    back.onclick = async () => {
      await api(`/api/problems/${plan.id}/revisions/${version.n}/restore`, {});
      await openRecord(plan.id);
      message(tr("Versión recuperada. La anterior también se conserva.", "Version restored. The one before is kept too."));
    };
    row.append(back);
    return row;
  }));
  if (!found.length) list.replaceChildren(node("li", tr("Este plan no ha cambiado desde que se guardó.", "This plan has not changed since it was saved.")));
};

window.addEventListener("hashchange", () => {
  const route = routeRecord();
  if (route && location.hash !== current) openRecord(route.id, route.type, route);
  else if (!route && current) setRecord(null, false);
});

function documentError(error) {
  $("record-error").hidden = false;
  $("record-error-message").textContent = error.status === 404
    ? tr("Este elemento ya no está", "This item is no longer available")
    : tr("No se pudo abrir el documento. Vuelve a intentarlo desde el historial.", "Could not open the document. Try again from history.");
  moveTo($("record-error"));
}

function arriveAtJob(job) {
  const row = [...$("plans").querySelectorAll("tr[data-job]")].find(item => item.dataset.job === job);
  if (row) {
    arrive(row, job);
    return true;
  }
  return arriveAtEditableJob(job);
}

function arriveAtEditableJob(job) {
  const index = problem.jobs.findIndex(item => item.id === job);
  if (index < 0) return false;
  showJobCard(index);
  arrive($("jobs").tBodies[0].rows[index].querySelector("input"), job);
  return true;
}

async function openRecord(id, type = "record", { job, material } = {}) {
  const revision = ++openRevision;
  const version = epoch;
  try {
    const record = await api("/api/records/" + encodeURIComponent(id));
    const validKind = type === "export" ? record.kind === "export" : ["problem", "run", "comparison"].includes(record.kind);
    if (!validKind) throw Object.assign(Error(), { status: 404 });
    if (revision !== openRevision || version !== epoch) return;
    if (record.kind === "export") {
      message("");
      $("export-heading").textContent = record.name;
      $("export-download").href = `/api/exports/${id}`;
      setRecord(record);
      arrive($("export-heading"), record.name);
      return;
    }
    if (record.kind === "comparison") {
      const pair = await Promise.all([record.base_id, record.variant_id].map(id => api("/api/records/" + encodeURIComponent(id))));
      if (revision !== openRevision || version !== epoch) return;
      const editable = record.lot_review ? pair[0] : pair[1];
      const inherited = new Set(record.lot_review?.calendar?.derived_due_jobs || []);
      const draft = inherited.size ? { ...editable.problem, jobs: editable.problem.jobs.map(job =>
        inherited.has(job.id) ? { ...job, due: null } : job) } : editable.problem;
      install(draft, { keepAddress: true, lotReview: record.lot_review });
      showRuns(pair, record);
      setRecord(record);
      message("");
      arrive($(record.lot_review ? "comparison" : "results-heading"), record.name);
      return;
    }
    const { id: _id, kind, uri, ...input } = record;
    let draft, draftUnavailable;
    if (kind === "problem" && lotRecordId(input.lot) === id) {
      draft = await api(lotEndpoint(input.lot) + "draft").catch(() => { draftUnavailable = true; });
    }
    const received = kind === "problem" && input.lot && input.jobs.some(job => !Object.keys(job.durations).length);
    const clean = draft?.problem ?? (received ? input : await api("/api/validate", kind === "run" ? record.problem : input));
    if (revision !== openRevision || version !== epoch) return;
    install(clean, { keepAddress: true, lotReview: draft });
    if (kind === "run") showRuns([record]);
    setRecord(record, true, { job, material });
    if (draftUnavailable) {
      message(tr("Se ha abierto el lote recibido. No se pudo recuperar el borrador.",
        "The received lot is open. The working draft could not be loaded."), true);
    } else if (draft) {
      message(tr("Borrador del lote recuperado.", "Lot draft restored."));
    } else {
      message(received
        ? tr("Lote recibido. Indica los tiempos por recurso de cada pedido para calcular.",
          "Lot received. Enter each job's resource times to calculate.")
        : "");
    }
    if (kind === "problem" && material) {
      if (adjustLotQuantity(material, true)) return;
      message(tr("El lote no contiene ese material.", "This lot does not include that material."), true);
    } else if (job && (kind === "run" || kind === "problem")) {
      if (kind === "run" ? arriveAtJob(job) : arriveAtEditableJob(job)) return;
      message(tr("Este documento no contiene ese pedido.", "This document does not include that job."), true);
    }
    arrive($(kind === "run" ? "results-heading" : "plan-heading"), record.name);
  } catch (error) {
    if (revision !== openRevision || version !== epoch) return;
    setRecord(null, false);
    message("");
    documentError(error);
  }
}

$("back-to-history").onclick = event => {
  event.preventDefault();
  setRecord(null);
  moveTo($("history-heading"));
};

for (const [id, field] of [
  ["name", "name"],
  ["unit", "unit"],
  ["change", "family_change"],
  ["horizon", "horizon"],
  ["objective", "objective"],
])
  bind(
    $(id),
    (v) =>
      (problem[field] = ["change", "horizon"].includes(id) ? number(v) : v),
  );
$("planner").onsubmit = (e) => {
  e.preventDefault();
  calculate();
};
$("compare").onclick = () => calculate(true);
$("add-resource").onclick = () => {
  let i = problem.resources.length + 1;
  while (problem.resources.includes(tr(`Recurso ${i}`, `Resource ${i}`))) i++;
  problem.resources.push(tr(`Recurso ${i}`, `Resource ${i}`));
  restoreLotClosures(lotClosures());
  changed();
  render();
};
$("add-job").onclick = () => {
  let i = problem.jobs.length + 1;
  while (problem.jobs.some((j) => j.id === `P${i}`)) i++;
  problem.jobs.push({
    id: `P${i}`,
    durations: {},
    release: 0,
    due: null,
    deadline: null,
    weight: 1,
    family: "",
    after: [],
  });
  changed();
  render();
  showJobCard(problem.jobs.length - 1);
};
async function savePlan(over) {
  if (busy || !formValid()) return;
  setBusy(true);
  try {
    const version = epoch;
    let saved;
    if (over) {
      const response = await fetch(`/api/problems/${over.id}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(problem) });
      if (!response.ok) throw Error((await response.json().catch(() => ({}))).detail || tr("No se pudo guardar", "Could not save"));
      saved = await response.json();
    } else saved = await api("/api/problems", structuredClone(problem));
    if (version === epoch) setRecord({ ...saved, kind: "problem" });
    await history();
    message(over ? tr("Guardado. La versión anterior se conserva.", "Saved. The earlier version is kept.") : tr("Guardado como plan nuevo.", "Saved as a new plan."));
  } catch (e) {
    message(e.message, true);
  } finally {
    setBusy(false);
  }
}
$("save").onclick = () => savePlan(editing);
$("save-as").onclick = () => savePlan(null);
$("blank").onclick = () => {
  const resource = tr("Recurso 1", "Resource 1");
  install({ name: tr("Plan nuevo", "New plan"), unit: "minutos", resources: [resource], jobs: [{ id: "P1", durations: {}, release: 0, due: null, deadline: null, weight: 1, family: "", after: [] }],
    unavailability: {}, recurring_unavailability: {}, family_change: 0, horizon: null, objective: "tardiness_then_makespan" });
  $("new-plan").open = false;
  moveTo($("name"));
};
const taskList = $("task-list");
$("from-list").onclick = () => { $("new-plan").open = false; $("task-error").textContent = ""; taskList.showModal(); $("task-text").focus(); };
$("task-cancel").onclick = () => taskList.close();
taskList.querySelector("form").onsubmit = async event => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  $("task-error").textContent = "";
  try {
    const answer = await api("/api/fit", { tasks: $("task-text").value, name: $("task-name").value.trim() || null, hours_per_day: Number($("task-hours").value) });
    taskList.close();
    await openRecord(answer.run_id);
    await history();
  } catch (error) {
    $("task-error").textContent = error.message;
  } finally {
    button.disabled = false;
  }
};
document.addEventListener("hoard-proposal-applied", () => { if (editing && current) void openRecord(editing.id); });
document.addEventListener("hoard-proposal-select", event => {
  const field = $("jobs").querySelector(`[data-proposal-path="${CSS.escape(event.detail?.change?.path || "")}"]`);
  if (field) { show("edit"); field.scrollIntoView({ block: "center", inline: "center" }); }
});
document.addEventListener("hoard-look", event => { const row = $("history").querySelector(`[data-hoard-thing="${CSS.escape(event.detail?.uri || "")}"]`); row?.focus({ preventScroll: true }); });
const command = (id, es, en, run, extra = {}) => ({ id, title: { es, en }, run, ...extra });
window.hoardGestures = Object.assign(window.hoardGestures || {}, {
  actions: things => [
    command("solve", "Calcular el plan", "Calculate the plan", () => calculate(), { icon: "play", keywords: "resolver orden solve schedule" }),
    command("priorities", "Comparar prioridades", "Compare priorities", () => calculate(true), { icon: "chart" }),
    command("save", "Guardar el plan", "Save the plan", () => savePlan(editing), { icon: "save" }),
    command("list", "Ver si llego a una lista de tareas", "See if a list of tasks fits", () => $("from-list").click(), { icon: "plus", keywords: "tiempo plazo encaje fit time" }),
    command("blank", "Empezar un plan vacío", "Start an empty plan", () => $("blank").click(), { icon: "plus" }),
    ...(things.length === 1 && things[0].app === "dantzig" && things[0].kind === "plan"
      ? [command("solve-saved", "Calcular este plan guardado", "Calculate this saved plan", async () => { await openRecord(things[0].id); await calculate(); }, { icon: "play" })] : []),
    ...(things.length === 1 && things[0].app === "dantzig" && things[0].kind === "run"
      ? [command("as-base", "Usar como base para comparar", "Use as the baseline", async () => { comparisonBase = await api("/api/records/" + things[0].id); message(tr("Base: ", "Baseline: ") + comparisonBase.name); }, { icon: "chart" })] : []),
  ],
  open: thing => { if (thing.app !== "dantzig" || !["plan", "run", "comparison"].includes(thing.kind)) return false; void openRecord(thing.id); },
});
$("save-lot-draft").onclick = async event => {
  const lot = problem?.lot;
  if (!lotRecordId(lot) || !formValid()) return;
  const version = epoch;
  const button = event.currentTarget;
  button.disabled = true;
  message(tr("Guardando borrador del lote…", "Saving lot draft…"));
  try {
    await api(lotEndpoint(lot) + "draft", { problem, ...lotInputs() });
    if (version !== epoch) return;
    if (!current) setRecord({ id: lotRecordId(lot), kind: "problem", uri: lot.plan.uri, name: problem.name });
    message(tr("Borrador guardado en el lote recibido.", "Draft saved to the received lot."));
  } catch (error) {
    if (version === epoch) message(error.message, true);
  } finally {
    button.disabled = false;
  }
};
$("example").onclick = async () => {
  try {
    $("new-plan").open = false;
    install(await api("/api/example"));
    message(
      tr("Ejemplo inventado cargado: seis pedidos, dos máquinas y cambio de familia.", "Example loaded with six jobs, two machines and a family changeover."),
    );
  } catch (e) {
    message(e.message, true);
  }
};
$("export-problem").onclick = () => download(problem, "dantzig-problema.json");
$("export-run").onclick = () =>
  download(runs.length === 1 ? runs[0] : runs, "dantzig-resultados.json");
$("refresh").onclick = () => history().catch((e) => message(e.message, true));
async function importFile(file) {
  if (/\.csv$/i.test(file.name)) {
    const bytes = await file.arrayBuffer();
    let text;
    try {
      text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
    } catch {
      text = new TextDecoder("windows-1252").decode(bytes);
    }
    return api("/api/orders/import", { text, name: file.name.slice(0, -4) });
  }
  const value = JSON.parse(await file.text());
  const input = value.kind === "run" || value.result ? value.problem : value;
  return api("/api/validate", Object.fromEntries(
    Object.entries(input).filter(([key]) => !["id", "kind", "uri"].includes(key)),
  ));
}

$("import").onchange = async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  try {
    const version = epoch;
    const clean = await importFile(file);
    if (version !== epoch) {
      message(
        tr("El borrador cambió durante la importación. Vuelve a importar para sustituirlo.", "The draft changed during import. Import again to replace it."),
      );
      return;
    }
    install(clean);
    $("new-plan").open = false;
    message(
      tr("Plan importado. Calcula para obtener un resultado actualizado.", "Problem imported. Calculate to get an updated result."),
    );
  } catch (error) {
    message(tr("No se pudo importar: ", "Could not import: ") + error.message, true);
  } finally {
    e.target.value = "";
  }
};
let atlasImportRevision = 0;
async function importAtlas(address, { append = false } = {}) {
  const match = /^hoard:\/\/atlas\/(project|file)\/([^/?#]+)$/.exec(address.trim());
  if (!match) {
    message(tr("Introduce la dirección de un proyecto o archivo de Atlas.", "Enter an Atlas project or file address."), true);
    return;
  }
  $("project-import").disabled = true;
  const version = epoch;
  const revision = ++atlasImportRevision;
  message(tr("Importando desde Atlas…", "Importing from Atlas…"));
  try {
    const item = "/api/atlas/" + match[1] + "s/" + encodeURIComponent(decodeURIComponent(match[2]));
    const data = append ? await api(item + "/append", problem) : await api(item + "/draft");
    if (revision !== atlasImportRevision) return;
    if (version !== epoch) {
      if (append) message(tr("El borrador cambió. Vuelve a añadir el CSV.", "The draft changed. Add the CSV again."), true);
      return;
    }
    if (!data.ok) {
      const detail = data.reason === "invalid_problem_json"
        ? tr("El JSON no contiene un problema de planificación.", "The JSON does not contain a scheduling problem.")
        : tr("No se pudo leer el elemento de Atlas.", "The Atlas item could not be loaded.");
      throw Error(detail);
    }
    install(data.draft);
    $("family-import").open = false;
    if (append) {
      let note = tr("Pedidos añadidos al borrador: ", "Orders added to the draft: ") + data.added + ".";
      if (data.file_unit !== problem.unit) {
        note += tr(" La unidad de importación es " + data.file_unit + ". Revisa los tiempos en " + problem.unit + ".",
          " The import unit is " + data.file_unit + ". Check the times in " + problem.unit + ".");
      }
      message(note);
      moveTo($("jobs-heading"));
    } else {
      const imported = data.format === "json"
        ? tr("Plan recuperado con sus condiciones originales.", "Plan loaded with its original conditions.")
        : tr("Pedidos importados. Revisa el borrador y calcula el plan.", "Orders imported. Check the draft and calculate the plan.");
      message(match[1] === "file" ? imported
        : tr("Borrador vinculado. Añade los recursos y pedidos.", "Draft linked. Add resources and jobs."));
      moveTo($("name"));
    }
  } catch (error) {
    if (version === epoch && revision === atlasImportRevision) message(error.message, true);
  } finally {
    if (revision === atlasImportRevision) $("project-import").disabled = false;
  }
}
$("project-import").onclick = () => importAtlas($("project-address").value);

const atlasProject = $("atlas-project");
const atlasFile = $("atlas-file");
const atlasFormat = $("atlas-format");
const atlasQuery = $("atlas-file-query");
const atlasState = $("atlas-picker-state");
const atlasMore = $("atlas-more-files");
const atlasUse = $("atlas-use-file");
const atlasAppend = $("atlas-append-file");
let atlasLoading = false;
let atlasFileRevision = 0;
let atlasSearchTimer;
let atlasNextOffset = null;

function refreshAtlasActions(available) {
  const csv = atlasFormat.value === "csv";
  atlasUse.textContent = csv ? tr("Importar CSV", "Import CSV") : tr("Abrir plan JSON", "Open JSON plan");
  atlasAppend.hidden = !csv;
  atlasUse.disabled = !available;
  atlasAppend.disabled = !available || !csv;
}

async function showAtlasFiles(offset = 0) {
  const revision = ++atlasFileRevision;
  if (!offset) atlasFile.replaceChildren();
  atlasFile.disabled = atlasMore.disabled = true;
  refreshAtlasActions(false);
  atlasQuery.disabled = !atlasProject.value;
  if (!atlasProject.value) {
    atlasMore.hidden = true;
    atlasState.textContent = "";
    return;
  }
  atlasState.textContent = tr("Cargando archivos…", "Loading files…");
  try {
    const params = new URLSearchParams({ query: atlasQuery.value, offset, file_format: atlasFormat.value });
    const data = await api("/api/atlas/projects/" + encodeURIComponent(atlasProject.value) + "/order-files?" + params);
    if (revision !== atlasFileRevision) return;
    if (!data.ok) throw Error();
    atlasFile.append(...data.items.map(item => new Option(item.name, item.uri)));
    const available = !!atlasFile.options.length;
    atlasFile.disabled = !available;
    refreshAtlasActions(available);
    atlasNextOffset = data.next_offset;
    atlasMore.hidden = atlasNextOffset === null;
    atlasMore.disabled = false;
    atlasState.textContent = atlasFile.options.length
      ? ""
      : atlasFormat.value === "json"
        ? tr("No se encontraron archivos JSON.", "No JSON files found.")
        : tr("No se encontraron archivos CSV.", "No CSV files found.");
  } catch {
    if (revision !== atlasFileRevision) return;
    const available = !!atlasFile.options.length;
    atlasFile.disabled = !available;
    refreshAtlasActions(available);
    atlasMore.disabled = atlasMore.hidden;
    atlasState.textContent = tr("No se pudieron cargar los archivos de Atlas.", "Could not load Atlas files.");
  }
}

atlasProject.onchange = atlasFormat.onchange = () => {
  clearTimeout(atlasSearchTimer);
  void showAtlasFiles();
};
atlasQuery.oninput = () => {
  atlasMore.disabled = true;
  refreshAtlasActions(false);
  atlasFileRevision++;
  clearTimeout(atlasSearchTimer);
  atlasSearchTimer = setTimeout(() => void showAtlasFiles(), 220);
};
atlasMore.onclick = () => void showAtlasFiles(atlasNextOffset);
async function useAtlasFile(append) {
  const snapshot = atlasFileRevision;
  refreshAtlasActions(false);
  await importAtlas(atlasFile.value, { append });
  if (snapshot === atlasFileRevision) refreshAtlasActions(!!atlasFile.value);
}
atlasUse.onclick = () => void useAtlasFile(false);
atlasAppend.onclick = () => void useAtlasFile(true);

$("family-import").addEventListener("toggle", async event => {
  if (!event.currentTarget.open || atlasLoading || atlasProject.options.length > 1) return;
  atlasLoading = true;
  atlasState.textContent = tr("Cargando proyectos…", "Loading projects…");
  try {
    const response = await api("/api/atlas/projects");
    if (!response.ok) throw Error();
    atlasProject.replaceChildren(new Option(tr("Elegir proyecto", "Choose a project"), ""),
      ...response.items.map(item => new Option(item.name, item.id)));
    atlasProject.disabled = !response.items.length;
    atlasState.textContent = response.items.length ? "" : tr("Atlas no devolvió proyectos.", "Atlas returned no projects.");
    if (response.items.length === 1) {
      atlasProject.value = response.items[0].id;
      await showAtlasFiles();
    }
  } catch {
    atlasState.textContent = tr("No se pudieron cargar los proyectos de Atlas.", "Could not load Atlas projects.");
  } finally {
    atlasLoading = false;
  }
});

async function prepareConfiguration(id, restored) {
  const resource = encodeURIComponent(tr("Preparación", "Preparation"));
  const version = epoch;
  message(tr("Cargando materiales…", "Loading materials…"));
  try {
    const draft = await api("/api/records/" + encodeURIComponent(id) + "/preparation?resource=" + resource);
    if (version !== epoch) return;
    install(draft);
    const url = new URL(location.href);
    url.searchParams.delete("configuration");
    window.history.replaceState(null, "", url);
    message(tr("Pedidos preparados. Indica el tiempo total de cada uno para calcular el plan.",
      "Jobs ready. Enter the total time for each job to calculate the plan."));
    moveTo($("jobs-heading"));
  } catch (error) {
    if (version !== epoch) return;
    if (restored) install(restored);
    message(tr("No se pudo abrir la lista de materiales.", "Could not open the bill of materials."), true);
  }
}
try {
  let restored;
  try {
    const raw = localStorage.getItem(key);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (!editable(parsed)) throw Error(tr("Formato de borrador desconocido", "Unknown draft format"));
      restored = parsed;
    }
  } catch {
    try {
      const raw = localStorage.getItem(key);
      if (raw) localStorage.setItem(key + ".recovery", raw);
    } catch {}
    message(
      tr("No se pudo interpretar el borrador anterior. Se ha conservado una copia de recuperación en este navegador.", "Could not read the previous draft. A recovery copy was kept in this browser."),
      true,
    );
  }
  if (wantedAtLoad) {
    message(tr("Abriendo documento…", "Opening document…"));
    await openRecord(wantedAtLoad.id, wantedAtLoad.type, wantedAtLoad);
  } else {
    const params = new URLSearchParams(location.search);
    const file = params.get("atlas_file");
    const project = params.get("project");
    const configuration = params.get("configuration");
    if (configuration) await prepareConfiguration(configuration, restored);
    else if (file) await importAtlas("hoard://atlas/file/" + encodeURIComponent(file));
    else if (project) await importAtlas("hoard://atlas/project/" + encodeURIComponent(project));
    else install(restored || await api("/api/example"), { keepAddress: true });
  }
} catch (error) {
  message(
    tr("No se pudo cargar la aplicación: ", "Could not load the app: ") +
      error.message +
      tr(". Recarga para reintentar.", ". Reload to try again."),
    true,
  );
}

void history();
for (const id of ["plans", "history", "export-detail", "notice", "comparison", "record-actions", "project-source", "lot-panel"]) linkReadOnly($(id));

// The shared Faustus panel reads the actual draft, never a DOM approximation.
window.hoardCopilot = {
  context: async () => ({
    active_objects: runs.map((run) => ({
      object_id: run.id,
      kind: "schedule_run",
      title: run.name,
    })),
    editor: {
      kind: "scheduling_problem",
      draft: structuredClone(problem),
      results: runs.map((run) => ({
        id: run.id,
        result: structuredClone(run.result),
      })),
    },
  }),
  onChange: () => history().catch((error) => message(error.message, true)),
};
