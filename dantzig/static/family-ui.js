import { enhance } from "/api/family/uri-links.js";
import "/api/family/related.js";

const requested = new URLSearchParams(location.search).get("lang");
export const lang = /^en(?:-|$)/i.test(requested || "") ? "en" : "es";
export const tr = (es, en) => lang === "en" ? en : es;

// The reasons the server gives when central memory returns no answer.
function memoryOutage(reason) {
  if (reason === "stopped" || reason === "memory_unavailable") {
    return tr("La memoria central está parada. Arráncala desde el Hub y vuelve a intentarlo.",
      "Central memory is stopped. Start it from the Hub and try again.");
  }
  if (reason === "timeout") {
    return tr("La memoria central tarda demasiado en contestar. Vuelve a intentarlo.",
      "Central memory is taking too long to answer. Try again.");
  }
  if (reason === "indexing") {
    return tr("La memoria central está preparando su índice. Vuelve a intentarlo en unos segundos.",
      "Central memory is building its index. Try again in a few seconds.");
  }
  return tr("La memoria central está en marcha, pero ha devuelto un error.",
    "Central memory is running but returned an error.");
}
const appUnreachable = () => tr("No se ha podido contactar con Dantzig.", "Could not reach Dantzig.");

export function localize() {
  document.documentElement.lang = lang;
  if (lang === "en") {
    for (const element of document.querySelectorAll("[data-en]")) {
      element.textContent = element.dataset.en;
    }
    for (const element of document.querySelectorAll("[data-en-placeholder]")) element.placeholder = element.dataset.enPlaceholder;
    for (const element of document.querySelectorAll("[data-en-label]")) {
      element.setAttribute("aria-label", element.dataset.enLabel);
    }
    for (const link of document.querySelectorAll("[data-app-page]")) {
      const url = new URL(link.href);
      url.searchParams.set("lang", lang);
      link.href = url.href;
    }
  }
  const link = document.getElementById("language");
  function languageHref() {
    const url = new URL(location.href);
    url.searchParams.set("lang", tr("en", "es"));
    link.href = url.href;
  }
  link.textContent = tr("English", "Español");
  link.lang = tr("en", "es");
  languageHref();
  window.addEventListener("hashchange", languageHref);
  link.addEventListener("pointerdown", languageHref);
  link.addEventListener("focus", languageHref);
}

const arrivalTimers = new WeakMap();

export function moveTo(target) {
  const smooth = !matchMedia("(prefers-reduced-motion: reduce)").matches;
  target.scrollIntoView({ block: "center", behavior: smooth ? "smooth" : "instant" });
  target.focus({ preventScroll: true });
}

export function arrive(target, title) {
  document.getElementById("arrival-status").textContent =
    tr(`Abierto desde la familia: ${title}`, `Opened from the family: ${title}`);
  target.setAttribute("data-hoard-arrived", "");
  moveTo(target);
  clearTimeout(arrivalTimers.get(target));
  arrivalTimers.set(target, setTimeout(() => target.removeAttribute("data-hoard-arrived"), 4000));
}

export function linkReadOnly(root) {
  return enhance(root, { lang, describe: false });
}

let activeReferences;

function actionButton(label, action) {
  const button = document.createElement("button");
  button.type = "button";
  button.textContent = label;
  button.onclick = action;
  return button;
}

function referencePanel(key) {
  const url = "/api/records/" + key + "/references";
  const panel = document.createElement("details");
  panel.id = "record-references";
  const heading = document.createElement("summary");
  heading.textContent = tr("Referencias guardadas", "Saved references");
  const list = document.createElement("ul");
  const status = document.createElement("p");
  status.setAttribute("role", "status");
  const form = document.createElement("form");
  form.className = "family-search-form";
  const address = document.createElement("input");
  address.required = true;
  address.placeholder = "hoard://";
  const addressLabel = document.createElement("label");
  addressLabel.append(tr("Dirección de familia", "Family address"), address);
  const title = document.createElement("input");
  const titleLabel = document.createElement("label");
  titleLabel.append(tr("Título (opcional)", "Title (optional)"), title);
  const save = document.createElement("button");
  save.textContent = tr("Guardar referencia", "Save reference");
  form.append(addressLabel, titleLabel, save);

  let revision = 0;
  let loaded = false;
  async function refresh() {
    const current = ++revision;
    status.textContent = tr("Cargando referencias…", "Loading references…");
    try {
      const http = await fetch(url);
      if (!http.ok) throw Error();
      const items = await http.json();
      if (current !== revision) return;
      loaded = true;
      list.replaceChildren();
      for (const item of items) {
        const row = document.createElement("li");
        const label = document.createElement(item.address.startsWith("hoard://") ? "a" : "span");
        if (label.tagName === "A") label.setAttribute("href", item.address);
        label.textContent = item.title;
        const remove = actionButton(tr("Retirar", "Remove"), async () => {
          remove.disabled = true;
          try {
            const query = new URLSearchParams({ address: item.address });
            const answer = await fetch(url + "?" + query, { method: "DELETE" });
            if (!answer.ok) throw Error();
            await refresh();
          } catch {
            status.textContent = tr("No se pudo retirar la referencia.", "Could not remove the reference.");
          } finally {
            remove.disabled = false;
          }
        });
        remove.setAttribute("aria-label", tr("Retirar ", "Remove ") + item.title);
        row.append(label, remove);
        list.append(row);
      }
      status.textContent = items.length ? "" : tr("Todavía no hay referencias.", "No saved references yet.");
    } catch {
      if (current === revision) {
        loaded = false;
        status.textContent = tr("No se pudieron cargar las referencias.", "Could not load references.");
      }
    }
  }

  async function add(address, title) {
    status.textContent = tr("Guardando referencia…", "Saving reference…");
    try {
      const http = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ address, title }),
      });
      if (!http.ok) throw Error();
      await refresh();
      return true;
    } catch {
      status.textContent = tr("No se pudo guardar la referencia.", "Could not save the reference.");
      return false;
    }
  }
  form.onsubmit = async event => {
    event.preventDefault();
    save.disabled = true;
    try {
      if (await add(address.value.trim(), title.value.trim())) form.reset();
    } finally {
      save.disabled = false;
    }
  };
  panel.ontoggle = () => {
    if (panel.open && !loaded) void refresh();
  };
  panel.append(heading, status, list, form);
  return { panel, add };
}

export function familySearch() {
  const panel = document.getElementById("family-search");
  const field = document.getElementById("family-query");
  const results = document.getElementById("family-search-results");
  const state = document.getElementById("family-search-state");
  const more = document.getElementById("family-search-more");
  let nextOffset = null;
  let activeQuery = "";
  let revision = 0;
  linkReadOnly(results);

  async function search(offset = 0) {
    const query = field.value.trim();
    if (query !== activeQuery) offset = 0;
    activeQuery = query;
    const current = ++revision;
    if (!offset) results.replaceChildren();
    more.hidden = true;
    if (!query) {
      state.textContent = tr("Escribe alguna palabra para buscar.", "Enter a word to search.");
      return;
    }
    state.textContent = tr("Buscando en la memoria central…", "Searching central memory…");
    try {
      const http = await fetch("/api/knowledge/search?" + new URLSearchParams({ query, offset }));
      const response = await http.json();
      if (current !== revision) return;
      if (!http.ok) throw Error();
      if (!response.ok) {
        state.textContent = memoryOutage(response.reason);
        return;
      }
      for (const item of response.items) {
        const row = document.createElement("li");
        const link = document.createElement("a");
        link.href = item.locator && !item.uri.includes("#")
          ? item.uri + "#" + encodeURIComponent(item.locator)
          : item.uri;
        link.textContent = item.title;
        row.append(link, document.createTextNode(" · " + item.app));
        if (item.snippet) {
          const snippet = document.createElement("p");
          snippet.textContent = item.snippet;
          row.append(snippet);
        }
        if (item.draft_file) {
          const draft = document.createElement("a");
          draft.href = "/?" + new URLSearchParams({ lang, atlas_file: item.draft_file });
          draft.textContent = tr("Importar pedidos", "Import orders");
          row.append(document.createTextNode(" "), draft);
        }
        const attach = actionButton(tr("Vincular al registro", "Link to record"), async () => {
          if (!activeReferences) return;
          const destination = activeReferences;
          attach.disabled = true;
          const applied = await destination.add(link.getAttribute("href"), item.title);
          if (destination === activeReferences) {
            state.textContent = applied
              ? tr("Referencia guardada en el registro abierto.", "Reference saved to the open record.")
              : tr("No se pudo guardar la referencia.", "Could not save the reference.");
          }
          attach.disabled = false;
        });
        attach.dataset.referenceAction = "";
        attach.hidden = !activeReferences;
        row.append(attach);
        results.append(row);
      }
      nextOffset = response.next_offset;
      more.hidden = nextOffset === null;
      state.textContent = !results.childElementCount
        ? tr("No se encontraron elementos.", "No items were found.")
        : response.cached ? tr("Resultados guardados de esta búsqueda.", "Saved results for this search.") : "";
    } catch {
      if (current === revision) {
        state.textContent = appUnreachable();
      }
    }
  }

  panel.querySelector("form").onsubmit = event => {
    event.preventDefault();
    void search();
  };
  more.onclick = () => void search(nextOffset);
  document.addEventListener("keydown", event => {
    if (!event.defaultPrevented && (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
      event.preventDefault();
      panel.open = true;
      field.focus();
    }
  });
}

export function recordActions() {
  const block = document.getElementById("record-actions");
  let activeUri;
  return (uri, { memory = true, plan = false } = {}) => {
    if (activeUri === uri) return;
    activeUri = uri;
    block.hidden = !uri;
    block.replaceChildren();
    const key = uri ? encodeURIComponent(uri.split("/").at(-1)) : null;
    activeReferences = key && memory ? referencePanel(key) : null;
    for (const action of document.querySelectorAll("[data-reference-action]")) action.hidden = !activeReferences;
    if (!key) return;

    const path = "/api/records/" + key + "/memory";
    const status = document.createElement("span");
    status.setAttribute("role", "status");
    const copy = actionButton(tr("Copiar dirección", "Copy address"), async () => {
      try {
        await navigator.clipboard.writeText(uri);
        status.textContent = tr("Dirección copiada.", "Address copied.");
      } catch {
        status.textContent = uri;
      }
    });
    block.append(copy);
    function memoryAction(label, method) {
      const control = actionButton(label, async () => {
        control.disabled = true;
        status.textContent = tr("Consultando la memoria central…", "Contacting central memory…");
        try {
          const response = await fetch(path, { method });
          const answer = response.ok && await response.json();
          if (answer?.queued) {
            status.textContent = (answer.ok ? "" : memoryOutage(answer.reason) + " ")
              + tr("La publicación queda en espera.", "The publication is queued.");
          } else if (!answer) {
            status.textContent = appUnreachable();
          } else if (!answer.ok) {
            status.textContent = memoryOutage(answer.reason);
          } else if (method === "POST") {
            status.textContent = tr("Publicado en la memoria central.", "Published to central memory.");
          } else if (answer.title) {
            const prefix = answer.cached
              ? tr("Última lectura: ", "Last available result: ")
              : tr("En la memoria central: ", "In central memory: ");
            status.textContent = prefix + answer.title;
          } else {
            status.textContent = tr("Este elemento aún no está en la memoria central.", "This item is not in central memory yet.");
          }
        } catch {
          status.textContent = appUnreachable();
        } finally {
          control.disabled = false;
        }
      });
      block.append(control);
    }
    if (memory) {
      memoryAction(tr("Consultar memoria", "Check memory"), "GET");
      memoryAction(tr("Publicar", "Publish"), "POST");
    }
    if (memory) {
      const project = actionButton(tr("Vincular a un proyecto", "Link to a project"), async () => {
        project.disabled = true;
        status.textContent = tr("Guardando en Atlas…", "Saving in Atlas…");
        try {
          const response = await fetch("/api/records/" + key + "/project", { method: "POST" });
          const answer = response.ok && await response.json();
          if (!answer?.uri) throw Error();
          status.textContent = answer.ok
            ? tr("Proyecto vinculado. ", "Project linked. ")
            : tr("Falta guardar la referencia. Pulsa Vincular para reintentar. ", "The reference is pending. Select Link to retry. ");
          status.append(document.createTextNode(answer.uri));
        } catch {
          status.textContent = tr("Atlas no está disponible ahora.", "Atlas is unavailable right now.");
        } finally {
          project.disabled = false;
        }
      });
      block.append(project);
    }
    if (plan) block.append(projectFileAction(decodeURIComponent(key), "problem"));
    block.append(status);
    if (activeReferences) block.append(activeReferences.panel);
  };
}

export function projectFileAction(recordId, format = "csv", label = null) {
  const block = document.createElement("div");
  const button = document.createElement("button");
  const status = document.createElement("span");
  status.setAttribute("role", "status");
  button.type = "button";
  const isPlan = format === "problem";
  button.textContent = label || (isPlan ? tr("Guardar plan en Atlas", "Save plan in Atlas") : tr("Guardar CSV en Atlas", "Save CSV in Atlas"));
  button.onclick = async () => {
    button.disabled = true;
    status.textContent = tr(" Guardando\u2026", " Saving\u2026");
    try {
      const response = await fetch("/api/records/" + encodeURIComponent(recordId) + "/project/" + format, { method: "POST" });
      const result = response.ok && await response.json();
      if (result?.ok) {
        const link = document.createElement("a");
        link.href = result.uri;
        link.textContent = tr("Abrir archivo", "Open file");
        status.textContent = tr(" Guardado en Atlas. ", " Saved in Atlas. ");
        status.append(link);
      } else if (result?.reason === "registration_pending") {
        status.textContent = tr(" Archivo escrito. Pulsa de nuevo para registrarlo.", " File written. Select Save again to register it.");
      } else {
        status.textContent = tr(" No se pudo guardar en Atlas.", " Could not save in Atlas.");
      }
    } catch {
      status.textContent = tr(" No se pudo contactar con Atlas.", " Could not reach Atlas.");
    } finally {
      button.disabled = false;
    }
  };
  block.className = "project-file-action";
  block.append(button, status);
  return block;
}

export function relatedPanel() {
  const element = document.getElementById("related");
  const section = document.getElementById("related-section");
  const shortcut = document.getElementById("related-shortcut");
  const shortcutLabel = tr("Relacionado", "Related");
  shortcut.textContent = shortcutLabel;
  const waiting = document.getElementById("related-waiting");
  const shadow = element.shadowRoot;
  const opener = enhance(shadow, { lang, describe: false });
  let timer;

  // Use the same resolver and open action as inline family links.
  function openRelated(event) {
    const anchor = event.composedPath().find(part => part.dataset?.uri);
    if (!anchor || (event.type === "auxclick" && event.button !== 1)) return;
    if (event.type === "click" && event.button !== 0) return;
    event.preventDefault();
    event.stopPropagation();
    opener.open(anchor, { tab: event.ctrlKey || event.metaKey || event.button === 1 });
  }
  shadow.addEventListener("click", openRelated, true);
  shadow.addEventListener("auxclick", openRelated, true);
  element.lang = lang;
  shortcut.onclick = () => moveTo(section);
  element.addEventListener("hoard-related-state", event => {
    clearTimeout(timer);
    waiting.textContent = "";
    const links = [...shadow.querySelectorAll("a[data-uri]")];
    for (const link of links) {
      link.dataset.hoardUri = link.dataset.uri;
    }
    shortcut.textContent = shortcutLabel + (links.length ? ` (${links.length})` : "");
    if (event.detail.state === "unavailable") {
      const note = shadow.querySelector(".note");
      if (note) note.textContent = element._data?.reason ? memoryOutage(element._data.reason) : appUnreachable();
    }
    if (event.detail.state === "loading") {
      timer = setTimeout(() => { waiting.textContent = tr("Sigue buscando…", "Still looking…"); }, 1200);
    }
  });
  return (uri, title) => {
    const visible = Boolean(uri);
    section.hidden = shortcut.hidden = !visible;
    if (element.getAttribute("uri") !== (uri || null)) shortcut.textContent = shortcutLabel;
    if (visible) {
      element.setAttribute("item-title", title || "");
      element.setAttribute("uri", uri);
    } else {
      clearTimeout(timer);
      waiting.textContent = "";
      element.removeAttribute("item-title");
      element.removeAttribute("uri");
    }
  };
}
